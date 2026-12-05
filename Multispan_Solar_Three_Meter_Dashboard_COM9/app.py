"""Live three-meter RS485 dashboard. Run: python app.py

Python standard library HTTP server + pyserial. Read-only Modbus RTU:
  2 x MFM-14DC-M1: battery charging / discharging
  1 x MFM-13-M1-E5-00: AC load

Only the background polling thread owns/opens the configured serial port. NO DEMO OR GENERATED VALUES.
"""
from __future__ import annotations

import argparse
import csv
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
import threading
import time
import webbrowser
from urllib.parse import urlparse

from modbus_rtu import ModbusError, RTUConnection, read_meter, validate_config

ROOT = Path(__file__).resolve().parent  # inside PyInstaller bundle for web assets
DATA_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
CONFIG_PATH = DATA_ROOT / "config.json"  # editable beside .exe when packaged
CSV_PATH = DATA_ROOT / "logs" / "meter_readings.csv"
CSV_GROUP_HEADER = ["timestamp_iso", "DC GENERATION", "", "", "", "DC Load", "", "", "", "AC Load", "", "", ""]
CSV_HEADERS = [
    "", "Vdc (V)", "Adc (A)", "Power(W)", "Energy (Kwh)",
    "Vdc (V)", "Adc (A)", "Power(W)", "Energy (Kwh)",
    "Vac (V)", "Aac (A)", "Power(W)", "Energy (Kwh)"
]


def load_config(path=CONFIG_PATH):
    with open(path, "r", encoding="utf-8") as stream:
        data = json.load(stream)
    validate_config(data)
    return data


class LiveMonitor:
    def __init__(self, config):
        self.config = config
        self.connection = RTUConnection(config["serial"])
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        history_size = max(20, int(config["monitoring"].get("history_points", 180)))
        self.history = {k: deque(maxlen=history_size) for k in config["meters"]}
        self.state = {}
        for key, meter in config["meters"].items():
            self.state[key] = {
                "label": meter.get("label", key),
                "model": meter.get("model", ""),
                "slave_id": meter.get("slave_id"),
                "enabled": bool(meter.get("enabled", True)),
                "status": "waiting" if meter.get("enabled", True) else "disabled",
                "error": None,
                "values": None,
                "last_good_iso": None,
                "last_attempt_iso": None,
            }
        self.last_poll_iso = None
        self.serial_error = None
        self._last_printed = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._loop, daemon=True, name="meter-poll")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=10)
        self.connection.close()

    @staticmethod
    def now_iso():
        return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    def _update(self, key, status, *, values=None, error=None):
        now = self.now_iso()
        with self.lock:
            meter = self.state[key]
            meter["status"] = status
            meter["values"] = values  # never display stale values as live
            meter["error"] = error
            meter["last_attempt_iso"] = now
            if status == "online":
                meter["last_good_iso"] = now
                self.history[key].append({"at": time.time(), **values})

    def _csv_add_cycle(self, now):
        """Append one wide row per poll cycle; failed meters remain blank, never stale."""
        if not self.config["monitoring"].get("csv_logging", True):
            return
        CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
        new_file = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
        try:
            with self.lock:
                meters = {k: dict(v) for k, v in self.state.items()}
            def fields(key):
                meter = meters.get(key, {})
                values = meter.get("values") if meter.get("status") == "online" else None
                if not values:
                    return ["", "", "", ""]
                return [values.get("voltage_v", ""), values.get("current_a", ""),
                        round(values.get("power_kw", 0) * 1000, 3), values.get("energy_kwh", "")]
            row = [now] + fields("dc_charging") + fields("dc_discharging") + fields("ac_load")
            with open(CSV_PATH, "a", newline="", encoding="utf-8-sig") as stream:
                writer = csv.writer(stream)
                if new_file:
                    writer.writerow(CSV_GROUP_HEADER)
                    writer.writerow(CSV_HEADERS)
                writer.writerow(row)
        except OSError as exc:
            print(f"[CSV] Cannot save logging file: {exc}", flush=True)

    def _loop(self):
        gap = float(self.config["monitoring"].get("poll_interval_seconds", 3))
        while not self.stop_event.is_set():
            with self.lock:
                self.last_poll_iso = self.now_iso()
            try:
                self.connection.open()
                with self.lock:
                    self.serial_error = None
            except ModbusError as exc:
                msg = str(exc)
                with self.lock:
                    self.serial_error = msg
                for key, cfg in self.config["meters"].items():
                    if cfg.get("enabled", True):
                        self._update(key, "error", error=msg)
                self._print_if_changed("[SERIAL] " + msg)
                self.stop_event.wait(gap)
                continue

            outcomes = []
            for key, cfg in self.config["meters"].items():
                if self.stop_event.is_set():
                    break
                if not cfg.get("enabled", True):
                    continue
                try:
                    values = read_meter(self.connection, key, cfg)
                    self._update(key, "online", values=values)
                    outcomes.append(f"{key}=online")
                except (ModbusError, ValueError, KeyError) as exc:
                    message = str(exc)
                    self._update(key, "error", error=message)
                    outcomes.append(f"{key}: {message}")
            self._csv_add_cycle(self.now_iso())
            self._print_if_changed("[MODBUS] " + " | ".join(outcomes))
            self.stop_event.wait(gap)

    def _print_if_changed(self, message):
        if message != self._last_printed:
            print(message, flush=True)
            self._last_printed = message

    def snapshot(self, include_history=False):
        with self.lock:
            data = {
                "timestamp": self.now_iso(),
                "serial_port": self.config["serial"]["port"],
                "baudrate": self.config["serial"]["baudrate"],
                "serial_error": self.serial_error,
                "poll_interval_seconds": self.config["monitoring"]["poll_interval_seconds"],
                "last_poll_iso": self.last_poll_iso,
                "meters": {k: dict(v) for k, v in self.state.items()},
                "real_data_only": True,
            }
            if include_history:
                data["history"] = {k: list(v) for k, v in self.history.items()}
        return data


class Handler(BaseHTTPRequestHandler):
    monitor: LiveMonitor = None

    def log_message(self, format, *args):
        if not self.path.startswith("/api/"):
            super().log_message(format, *args)

    def send_bytes(self, data: bytes, content_type: str, status=200, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def send_json(self, payload, status=200):
        self.send_bytes(json.dumps(payload, allow_nan=False).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/live":
            return self.send_json(self.monitor.snapshot(False))
        if path == "/api/history":
            return self.send_json(self.monitor.snapshot(True))
        if path == "/api/ports":
            try:
                from serial.tools import list_ports
                ports = [{"device": p.device, "description": p.description} for p in list_ports.comports()]
            except ImportError:
                ports = []
            return self.send_json({"ports": ports})
        if path == "/api/export":
            if CSV_PATH.exists():
                return self.send_bytes(CSV_PATH.read_bytes(), "text/csv; charset=utf-8", filename="multispan_meter_readings.csv")
            return self.send_json({"error": "No meter readings logged yet."}, 404)
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/dashboard.js": ("dashboard.js", "application/javascript; charset=utf-8"),
        }
        if path in assets:
            filename, content_type = assets[path]
            return self.send_bytes((ROOT / "web" / filename).read_bytes(), content_type)
        return self.send_json({"error": "Not found"}, 404)


def main():
    args = argparse.ArgumentParser(description="Multispan three-meter live RS485 dashboard")
    args.add_argument("--config", type=Path, default=CONFIG_PATH)
    parsed = args.parse_args()
    config = load_config(parsed.config)
    host = config["web"].get("host", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("For safety, web.host must be 127.0.0.1 or localhost")
    port = int(config["web"].get("port", 8765))
    Handler.monitor = monitor = LiveMonitor(config)
    httpd = ThreadingHTTPServer((host, port), Handler)  # bind before opening the configured serial port
    print(f"LIVE RS485 dashboard: http://127.0.0.1:{port}", flush=True)
    print(f"RS485 serial: {config['serial']['port']}; real readings only, no demo data", flush=True)
    print("Press Ctrl+C to stop and release the serial port.", flush=True)
    monitor.start()
    # Use the user's browser as the desktop UI; server is bound before launching it.
    try:
        webbrowser.open(f"http://127.0.0.1:{port}")
    except Exception:
        pass
    try:
        httpd.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\nShutting down dashboard...", flush=True)
    finally:
        httpd.server_close()
        monitor.stop()


if __name__ == "__main__":
    main()
