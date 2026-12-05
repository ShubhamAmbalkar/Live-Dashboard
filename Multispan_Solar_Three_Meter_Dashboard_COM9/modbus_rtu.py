"""Read-only Modbus RTU communication for Multispan energy meters.

Only function codes 03 and 04 are implemented. NO write operations exist.
Register addresses are zero-based offsets, NOT slave IDs.
"""
from __future__ import annotations

import math
import struct
import time
from typing import Dict, Iterable, List, Mapping, Sequence, Tuple


class ModbusError(Exception):
    """A serial, protocol or meter decoding error."""


def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc & 0xFFFF


def make_request(slave_id: int, function: int, start: int, count: int) -> bytes:
    if not (1 <= slave_id <= 247):
        raise ModbusError(f"Invalid slave ID {slave_id}; use the ADDR set on the physical meter")
    if function not in (3, 4):
        raise ModbusError("Safety restriction: only Modbus read functions 03 and 04 are supported")
    if not (0 <= start <= 65535 and 1 <= count <= 125 and start + count <= 65536):
        raise ModbusError("Invalid Modbus register address/count")
    data = struct.pack(">BBHH", slave_id, function, start, count)
    return data + struct.pack("<H", crc16(data))


def f32(registers: Sequence[int], layout: str) -> float:
    """Interpret two Modbus registers according to configurable byte layout.

    ABCD = standard register order, CDAB = word swap,
    BADC = byte swap per word, DCBA = full reversal.
    """
    if len(registers) != 2:
        raise ModbusError("A Float32 value needs two 16-bit registers")
    raw = struct.pack(">HH", *registers)
    permutations = {
        "ABCD": (0, 1, 2, 3),
        "BADC": (1, 0, 3, 2),
        "CDAB": (2, 3, 0, 1),
        "DCBA": (3, 2, 1, 0),
    }
    layout = layout.upper()
    if layout not in permutations:
        raise ModbusError(f"Unsupported float_layout '{layout}'")
    number = struct.unpack(">f", bytes(raw[i] for i in permutations[layout]))[0]
    if not math.isfinite(number):
        raise ModbusError(f"Invalid Float32 ({number}); check float_layout")
    return number


class RTUConnection:
    """One serial connection shared sequentially by all configured meters."""

    def __init__(self, config: dict):
        self.config = config
        self.serial = None

    def open(self):
        if self.serial is not None and self.serial.is_open:
            return
        try:
            import serial  # installed with: pip install pyserial
            self.serial = serial.Serial(
                port=self.config["port"],
                baudrate=int(self.config["baudrate"]),
                parity=str(self.config.get("parity", "N")).upper(),
                bytesize=int(self.config.get("bytesize", 8)),
                stopbits=int(self.config.get("stopbits", 1)),
                timeout=float(self.config.get("timeout_seconds", 1.2)),
                write_timeout=float(self.config.get("timeout_seconds", 1.2)),
            )
        except Exception as exc:
            self.serial = None
            raise ModbusError(f"Cannot open {self.config['port']}: {exc}") from exc

    def close(self):
        if self.serial is not None:
            try:
                self.serial.close()
            except Exception:
                pass
            self.serial = None

    def _read_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            part = self.serial.read(n - len(out))
            if not part:
                break
            out.extend(part)
        return bytes(out)

    def read_registers(self, slave_id: int, function: int, start: int, count: int) -> List[int]:
        """Read holding/input registers; validate slave, function, count, and CRC."""
        if self.serial is None or not self.serial.is_open:
            raise ModbusError("Serial connection is closed")
        request = make_request(slave_id, function, start, count)
        try:
            self.serial.reset_input_buffer()
            self.serial.write(request)
            self.serial.flush()
            header = self._read_exact(3)
            if len(header) < 3:
                raise ModbusError(
                    f"Slave {slave_id}: no response on {self.config['port']} "
                    f"(check meter ADDR, baud/parity, A/B wiring, and power)"
                )
            if header[0] != slave_id:
                raise ModbusError(f"Expected slave {slave_id}; received address {header[0]}")
            if header[1] == (function | 0x80):
                crc_bytes = self._read_exact(2)
                frame = header + crc_bytes
                if len(crc_bytes) != 2 or crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
                    raise ModbusError("Invalid exception response CRC")
                raise ModbusError(f"Slave {slave_id}: Modbus exception 0x{header[2]:02X}; check function/register")
            if header[1] != function:
                raise ModbusError(f"Slave {slave_id}: unexpected response function {header[1]}")
            if header[2] != count * 2:
                raise ModbusError(f"Slave {slave_id}: expected {count*2} bytes, got {header[2]}")
            payload = self._read_exact(header[2] + 2)
            if len(payload) != header[2] + 2:
                raise ModbusError(f"Slave {slave_id}: incomplete response")
            frame = header + payload
            if crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
                raise ModbusError(f"Slave {slave_id}: response CRC mismatch; check bus interference")
            return list(struct.unpack(">" + "H" * count, payload[:-2]))
        except ModbusError:
            raise
        except Exception as exc:
            self.close()  # on a physical disconnect, re-open on next polling cycle
            raise ModbusError(f"Serial communication error: {exc}") from exc
        finally:
            time.sleep(max(0.0, float(self.config.get("frame_gap_seconds", 0.06))))


def register_blocks(addresses: Iterable[int], max_count: int = 32) -> List[Tuple[int, int]]:
    """Group nearby 2-register Float32 values; avoid reading undocumented gaps."""
    points = sorted(set(int(a) for a in addresses))
    if not points:
        raise ModbusError("No registers configured")
    result: List[Tuple[int, int]] = []
    begin = last = points[0]
    for start in points[1:]:
        if start <= last + 2 and start - begin + 2 <= max_count:
            last = start
        else:
            result.append((begin, last - begin + 2))
            begin = last = start
    result.append((begin, last - begin + 2))
    return result


def decode_measurements(kind: str, regs: Mapping[str, int], words: Mapping[int, int], layout: str) -> Dict[str, float]:
    def value(name: str) -> float:
        a = int(regs[name])
        if a not in words or a + 1 not in words:
            raise ModbusError(f"Missing {name} register at {a}")
        return f32([words[a], words[a + 1]], layout)

    energy = value("kwh_whole") + value("kwh_fraction")
    voltage = value("voltage")
    current = value("current")
    power = value("power")
    code = value("power_unit")
    if abs(code - round(code)) > 0.1:
        raise ModbusError(f"Unexpected power-unit value {code:.4g}; check float_layout")
    unit = int(round(code))
    if kind in ("dc_charging", "dc_discharging"):
        if unit == 0:
            power_kw = power / 1000.0  # W
        elif unit == 1:
            power_kw = power  # kW
        else:
            raise ModbusError(f"DC power unit must be 0 (W) or 1 (kW); got {unit}")
    else:
        if unit == 1:
            power_kw = power  # kW
        elif unit == 2:
            power_kw = power * 1000.0  # MW -> kW
        else:
            raise ModbusError(f"AC power unit must be 1 (kW) or 2 (MW); got {unit}")
        if "voltage_unit" in regs:
            vcode = value("voltage_unit")
            if abs(vcode - round(vcode)) > 0.1:
                raise ModbusError(f"Unexpected AC voltage-unit value {vcode:.4g}")
            if int(round(vcode)) == 1:
                voltage *= 1000.0  # kV -> V
            elif int(round(vcode)) != 0:
                raise ModbusError(f"AC voltage unit must be 0 (V) or 1 (kV); got {vcode}")

    # Keep signed readings where the meter supplies them; discharging polarity may be negative.
    return {
        "voltage_v": round(voltage, 5),
        "current_a": round(current, 5),
        "power_kw": round(power_kw, 6),
        "energy_kwh": round(energy, 6),
    }


def read_meter(bus: RTUConnection, kind: str, settings: Mapping) -> Dict[str, float]:
    addresses = settings["registers"]
    raw: Dict[int, int] = {}
    for begin, count in register_blocks(addresses.values()):
        frame = bus.read_registers(
            int(settings["slave_id"]), int(settings.get("function", 3)), begin, count
        )
        raw.update({begin + i: word for i, word in enumerate(frame)})
    return decode_measurements(kind, addresses, raw, str(settings.get("float_layout", "ABCD")))


def validate_config(config: Mapping) -> None:
    serial_config = config["serial"]
    if not serial_config.get("port"):
        raise ValueError("serial.port is required")
    if int(serial_config["baudrate"]) <= 0 or float(serial_config["timeout_seconds"]) <= 0:
        raise ValueError("Invalid baud rate or timeout")
    enabled = [(key, meter) for key, meter in config["meters"].items() if meter.get("enabled", True)]
    if not enabled:
        raise ValueError("At least one meter must be enabled")
    ids = [int(m["slave_id"]) for _, m in enabled]
    if len(set(ids)) != len(ids):
        raise ValueError("Each enabled meter must use a UNIQUE slave_id on the RS485 bus")
    for name, meter in enabled:
        if name not in ("dc_charging", "dc_discharging", "ac_load"):
            raise ValueError(f"Unknown meter '{name}'. Use dc_charging, dc_discharging, ac_load")
        if not 1 <= int(meter["slave_id"]) <= 127:
            raise ValueError(f"{name}: slave_id must be between 1 and 127")
        if int(meter.get("function", 3)) not in (3, 4):
            raise ValueError(f"{name}: function must be 3 or 4")
        if str(meter.get("float_layout", "ABCD")).upper() not in ("ABCD", "BADC", "CDAB", "DCBA"):
            raise ValueError(f"{name}: invalid float_layout")
        for key in ("kwh_whole", "kwh_fraction", "voltage", "current", "power", "power_unit"):
            if key not in meter["registers"]:
                raise ValueError(f"{name}: missing registers.{key}")
        for key, address in meter["registers"].items():
            if not 0 <= int(address) <= 65534:
                raise ValueError(f"{name}: invalid registers.{key}")
    if float(config["monitoring"]["poll_interval_seconds"]) < 0.2:
        raise ValueError("monitoring.poll_interval_seconds must be >= 0.2")
