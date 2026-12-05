"""Run when the dashboard is CLOSED: python test_com_port.py"""
import json
from pathlib import Path

import serial

conf = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8"))["serial"]
port = conf["port"]
try:
    with serial.Serial(port=port, baudrate=conf["baudrate"], timeout=1):
        print(f"SUCCESS: {port} opens. This tests the converter, not meter response.")
except Exception as exc:
    print(f"ERROR opening {port}: {exc}")
    print("Close all dashboards/Modbus Poll/Arduino Serial Monitor, then retry.")
