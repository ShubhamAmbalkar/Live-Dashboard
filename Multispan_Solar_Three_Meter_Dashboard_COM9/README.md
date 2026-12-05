# Multispan Solar Monitoring — Live RS485 Dashboard (COM9)

A complete **real-data-only** web-based Windows dashboard for three meters on **one** USB-to-RS485 converter. It runs locally in your web browser at http://127.0.0.1:8765, with **no demo/sample meter readings**. A browser window on your desktop is the interface; the local Python process reads the configured COM port (default COM9).

## Physical configuration

| Meter | Purpose | Config name | Initial ADDR / Slave ID |
| --- | --- | --- | --- |
| Multispan MFM-14DC-M1 | DC battery charging | `dc_charging` | 2 (example; verify on meter) |
| Multispan MFM-14DC-M1 | DC battery discharging | `dc_discharging` | 3 (example; verify on meter) |
| Multispan MFM-13-M1-E5-00 | AC load output | `ac_load` | 1 (last known setting) |

**Slave IDs 2 and 3 are example defaults, not detected addresses.** The AC meter ADDR was previously reported as 1; this package retains that setting. Verify all three physical ADDR values and set each `slave_id` in `config.json` to match. Each physical meter must have a unique ID if they share an RS485 bus. Changing the COM port does not change a meter ADDR.

**AC INPUT vs OUTPUT:** This project polls just **one AC meter** (`ac_load`). Unlike a previous configuration, it does **not** attempt to poll `ac_input` and `ac_output` as if both exist. If you really have an additional AC meter, the source code needs extension and another unique slave ID.

## Start on Windows

1. Check **Device Manager → Ports (COM & LPT)** for your USB-RS485 converter's COM number; the package defaults to `COM9` based on the last reported Windows port. Change `serial.port` in `config.json` if Device Manager shows a different port.
2. Close Modbus Poll, Arduino Serial Monitor, other dashboards, and any other applications using COM9 (or the configured COM port). **Only one process can open a COM port at a time.**
3. Connect all three meters in a properly wired RS485 multidrop bus, following the device manuals; **meter power and CT/shunt/voltage wiring must be safely performed by a competent electrician**. Use the documented D+/D- / A/B polarity and bus termination. Never open-circuit an energized CT secondary.
4. Verify each meter's communications: 9600 baud, none parity, 8 bits, 1 stop bit, and each distinct ADDR (or edit JSON to match the actual settings). Do not confuse the **DC Current register 6** with **Slave ID 6**.
5. Install Python 3.10 or later and run `start_dashboard.bat`. This installs `pyserial`, launches the local HTTP server, and opens the default browser. Or execute:
   ```cmd
   py -3 -m pip install -r requirements.txt
   py -3 app.py
   ```
6. Open **http://127.0.0.1:8765** on the **same laptop**. You should see DC generation/charging, DC load/battery discharging, and AC load panels. Actual readings appear only after successful Modbus responses.
7. Stop the server with **Ctrl+C** to release the configured COM port.

If you only want to check whether Windows allows opening COM9, **stop the server first** and run `py -3 test_com_port.py`.

To test exactly **one live register** and print raw readings + all four Float32 layout interpretations, close the dashboard and run `py -3 probe_meter.py ac_load voltage` or `py -3 probe_meter.py dc_charging current`. These probes send read-only Modbus requests and do not modify meters.

## Editable config.json

The `serial` block configures the **one physical USB-to-RS485 port** (default COM9). The `meters` block lists **separate slave IDs**, register maps, Float32 layouts, and optional enable flags. Save the file and **restart the server** after any config change.

### Registers (zero-based offsets)

Each Float32 value occupies **2 consecutive 16-bit Modbus registers**.

| Field | DC MFM-14DC-M1 | AC MFM-13-M1 family |
| --- | ---: | ---: |
| kWh whole part | 0 | 0 |
| kWh fractional part | 2 | 2 |
| Voltage | 4 | 12 (L1-N) |
| Voltage unit flag | — | 14 (0=V, 1=kV) |
| Current | 6 | 44 (L1) |
| Power | 8 | 84 (total kW/MW) |
| Power unit flag | 10 (0=W, 1=kW) | 86 (1=kW, 2=MW) |

These addresses derive from the Multispan MFM-14DC-M1 manual and **MFM-13-M1 family** register map. The exact MFM-13-M1-E5-00 firmware hasn't been verified against the user's physical device. **Compare readings on the meter LCD** and its exact manual before trusting the data. Modbus FC03 is used by default; choose `function:4` per meter if the documented version supports input-register reads instead.

### Float byte layout

`float_layout` can be one of `ABCD`, `BADC`, `CDAB`, or `DCBA`. The default DC setting is `CDAB`, based on the preceding project; this is **not confirmed on the physical hardware**. The default AC setting is `ABCD`, matching your last posted configuration. Multispan describes the DC float as *32-bit Little Endian Byte Swap*, but different software tools label byte orders differently. **If values are zero, impossible, or the unit flag errors, verify the manufacturer byte order with the actual LCD and change only that meter's `float_layout`.**

### Computations

- `energy_kwh = kwh_whole + kwh_fraction` (both are Float32)
- DC `power_kw`: Watt status 0 ⇒ divide measured W by 1000; kW status 1 ⇒ use the measured value as kW
- AC `power_kw`: unit 1 ⇒ kW; unit 2 ⇒ MW × 1000
- AC voltage: unit 0 ⇒ V; unit 1 ⇒ kV × 1000
- The code preserves sign on current/power; a reverse-oriented DC shunt may show negative values.
- History graphs are from successful reads only. On timeout, the main card shows `—` and a clear error, never previous readings presented as live.

## Troubleshooting

| Error | What to check |
| --- | --- |
| `Access is denied` opening COM9 | Another dashboard/Modbus Poll/serial monitor still holds the port; close it, stop stale Python servers, reconnect converter. |
| `no response on COM9` | Physical meter ADDR vs JSON slave_id, baud/parity, D+/D- pair, proper meter supply, and whether a meter is actually connected. Test **one** meter at a time. |
| `exception 0x02` | Register offset incompatible with the exact firmware. Compare with the exact model manual. |
| `CRC mismatch` | RS485 noise, grounding/reference, line termination/bias, or wiring; verify with an electrician. |
| `unexpected unit value` or implausible numbers | Float32 layout, exact register map, voltage/current transformer settings, and unit scaling. |
| Dashboard blank | Check terminal window; Python process must be running, visit port 8765, not port 5000. |

**Avoid mixing Python files/configuration from older projects** that refer to `ac_input_meter`, `ac_output_meter`, and old COM3/COM5 configurations. Use the files in this ZIP together.

## Graphs, logging and APIs

The dashboard plots DC generation voltage against time, AC load active power (kW) against time, cumulative AC energy (kWh) against time, and battery voltage and discharge current are displayed on the DC load/battery discharging card, and discharge current is plotted against time. The graphs use successful Modbus reads only. The CSV download at the top exports timestamped rows for all three meters.

Successful readings append to `logs/meter_readings.csv`. The dashboard button **Download CSV** downloads the collected readings. CSV and live readings stay on your laptop.

- `/api/live`: newest read status, meter IDs, errors and measurements
- `/api/history`: history of successful readings (up to `monitoring.history_points` per meter)
- `/api/ports`: currently available Windows serial ports
- `/api/export`: download CSV when readings exist

### Optional: build a Windows EXE

Double-click `build_exe_windows.bat` on Windows to install PyInstaller and produce `dist/MultispanSolarMonitor/MultispanSolarMonitor.exe`. Keep that EXE and its `_internal` folder together, and edit `config.json` **beside the EXE**. The EXE opens the same local browser-based dashboard; no Python installation is required to *run* the built EXE. This build has not been executed in the current environment (Windows is required).

The HTTP server binds only to **127.0.0.1**, and the Modbus transport sends **only read FC03/FC04**. No write commands, kWh resets, or configuration changes are implemented. The application has not been tested with your physical meter; it must be validated against the displays and actual network configuration.

## Offline software tests

Run `py -3 -m unittest discover -s tests -v`. Protocol tests use **synthetic test responses inside the test suite**, never displayed as actual meter measurements and never used by the live application.

## Manual sources

- Multispan MFM-14DC-M1 manual: https://multispanindia.com/document/pdf/images/147836MFM%2014DC-M1.pdf
- MFM-13-M1 family Modbus map: https://www.easymanua.ls/multispan/mfm-13-m1/manual?p=7
- Multispan MFM-13-M1 product page: https://multispanindia.com/product-detail.php/multifunction-meter-3-line-display-mfm-13m1


### CSV export format
The CSV export is a wide, timestamped table with two header rows: grouped headings for DC GENERATION, DC Load and AC Load, followed by voltage, current, power in watts and energy in kWh. Each row represents one polling cycle. If a meter fails to respond in that cycle, its cells are left blank rather than filled with stale readings.


## One-click desktop shortcut (no CMD window)

1. Extract this ZIP to a permanent folder, for example `C:\SimuSoft\SolarDashboard`.
2. Ensure Python 3.10+ is installed on Windows. Python is required for this version.
3. Double-click `Setup_Desktop_Shortcut.bat` once. It installs `pyserial` and creates a desktop shortcut named **SimuSoft Solar Dashboard**.
4. Double-click the desktop shortcut. The dashboard opens in your default browser at `http://127.0.0.1:8765`; the Python process runs without a visible console window.
5. Use `STOP_DASHBOARD.bat` in the extracted project folder when you want to stop the dashboard and release the COM port.

Keep the extracted project folder in the same location after creating the shortcut. Check `config.json` for the COM port and meter slave IDs before starting. The default COM port is COM9. Live readings still require the meters and RS485 wiring to respond.
