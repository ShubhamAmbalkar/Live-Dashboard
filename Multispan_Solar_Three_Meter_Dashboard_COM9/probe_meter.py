"""Diagnose ONE meter/register without the dashboard running.

Examples:
  py -3 probe_meter.py ac_load voltage
  py -3 probe_meter.py dc_charging current
  py -3 probe_meter.py dc_discharging power_unit

Print raw 16-bit registers and possible Float32 interpretations. Read-only.
"""
import argparse
from pathlib import Path
import json
from modbus_rtu import RTUConnection, f32, ModbusError

ROOT = Path(__file__).resolve().parent
p = argparse.ArgumentParser()
p.add_argument("meter", choices=["dc_charging", "dc_discharging", "ac_load"])
p.add_argument("field", choices=["voltage", "current", "power", "power_unit", "kwh_whole", "kwh_fraction", "voltage_unit"])
a = p.parse_args()
config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
meter = config["meters"][a.meter]
if a.field not in meter["registers"]:
    p.error(f"{a.field} does not exist for {a.meter}")
reg = int(meter["registers"][a.field])
print(f"Testing {a.meter} / {a.field} on {config['serial']['port']}, Slave {meter['slave_id']}, Register {reg}")
print("Close the dashboard and Modbus Poll first; otherwise the configured COM port will be locked.")
bus = RTUConnection(config["serial"])
try:
    bus.open()
    words = bus.read_registers(int(meter["slave_id"]), int(meter.get("function",3)), reg, 2)
    print("SUCCESS: Raw registers:", [f"0x{x:04X}" for x in words])
    for layout in ("ABCD", "BADC", "CDAB", "DCBA"):
        try:
            print(f"  {layout}: {f32(words, layout):.7g}")
        except ModbusError as exc:
            print(f"  {layout}: {exc}")
    print("Compare candidates to the actual meter LCD; then edit its float_layout in config.json.")
except ModbusError as exc:
    print("FAILED:", exc)
finally:
    bus.close()
