import json
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from modbus_rtu import (
    ModbusError, RTUConnection, crc16, f32, make_request, read_meter,
    decode_measurements, register_blocks, validate_config,
)

ROOT = Path(__file__).resolve().parents[1]


def put_float(raw, addr, number, layout="ABCD"):
    canonical = struct.pack(">f", float(number))
    perms = {"ABCD": (0,1,2,3), "BADC": (1,0,3,2), "CDAB": (2,3,0,1), "DCBA": (3,2,1,0)}
    inverted = [0,0,0,0]
    for i, p in enumerate(perms[layout]):
        inverted[p] = canonical[i]
    data = bytes(inverted)
    w1, w2 = struct.unpack(">HH",data)
    raw[addr], raw[addr+1] = w1, w2


class FakeSerial:
    is_open = True
    def __init__(self, register_bank, valid_slave=3, exception=False):
        self.bank = register_bank
        self.slave = valid_slave
        self.response = b""
        self.sent = []
        self.exception = exception
    def reset_input_buffer(self):
        self.response = b""
    def write(self, request):
        self.sent.append(request)
        slave, function, start, count = struct.unpack(">BBHH",request[:6])
        if slave != self.slave:
            self.response = b""  # model a no-response timeout
        elif self.exception:
            packet = bytes([slave,function | 0x80,2])
            self.response = packet + struct.pack("<H",crc16(packet))
        else:
            values = [self.bank.get(addr,0) for addr in range(start,start+count)]
            packet = bytes([slave,function,count*2]) + struct.pack(">"+"H"*count,*values)
            self.response = packet + struct.pack("<H",crc16(packet))
    def flush(self): pass
    def read(self, size):
        first,self.response = self.response[:size],self.response[size:]
        return first
    def close(self): self.is_open = False


class ProtocolTests(unittest.TestCase):
    def test_crc_known_modbus_request(self):
        self.assertEqual(make_request(1,3,0,2).hex(),"010300000002c40b")

    def test_read_functions_only(self):
        with self.assertRaises(ModbusError): make_request(1,6,0,2)
        with self.assertRaises(ModbusError): make_request(1,3,0,126)

    def test_float_layouts(self):
        for order in ("ABCD", "BADC", "CDAB", "DCBA"):
            bank={};put_float(bank,0,230.5,order)
            self.assertAlmostEqual(f32((bank[0],bank[1]),order),230.5,places=4)

    def test_dc_read_all_in_one_block(self):
        cfg=json.loads((ROOT/"config.json").read_text())
        m=cfg["meters"]["dc_charging"]
        bank={}
        for key, value in (("kwh_whole",1234),("kwh_fraction",0.25),("voltage",12.7),
                           ("current",7.5),("power",95.25),("power_unit",0)):
            put_float(bank,m["registers"][key],value,m["float_layout"])
        bus=RTUConnection(cfg["serial"])
        bus.serial=FakeSerial(bank,valid_slave=m["slave_id"])
        result=read_meter(bus,"dc_charging",m)
        self.assertAlmostEqual(result["voltage_v"],12.7,places=3)
        self.assertAlmostEqual(result["current_a"],7.5,places=4)
        self.assertAlmostEqual(result["power_kw"],0.09525,places=6)
        self.assertAlmostEqual(result["energy_kwh"],1234.25,places=4)
        self.assertEqual(len(bus.serial.sent),1)
        self.assertEqual(struct.unpack(">H",bus.serial.sent[0][4:6])[0],12)

    def test_ac_sparse_blocks_and_units(self):
        cfg=json.loads((ROOT/"config.json").read_text())
        m=cfg["meters"]["ac_load"]
        bank={}
        for key, val in (("kwh_whole",140), ("kwh_fraction",.75), ("voltage",.23),
                         ("voltage_unit",1), ("current",2.5), ("power",.0015), ("power_unit",2)):
            put_float(bank,m["registers"][key],val,m["float_layout"])
        bus=RTUConnection(cfg["serial"])
        bus.serial=FakeSerial(bank,valid_slave=m["slave_id"])
        reading=read_meter(bus,"ac_load",m)
        self.assertEqual(reading["voltage_v"],230.0)
        self.assertEqual(reading["power_kw"],1.5)
        self.assertEqual(reading["energy_kwh"],140.75)
        frames=bus.serial.sent
        self.assertEqual([(struct.unpack(">H",f[2:4])[0],struct.unpack(">H",f[4:6])[0]) for f in frames],
                         [(0,4),(12,4),(44,2),(84,4)])

    def test_modbus_exception_handled(self):
        cfg=json.loads((ROOT/"config.json").read_text())
        bus=RTUConnection(cfg["serial"])
        bus.serial=FakeSerial({},valid_slave=3,exception=True)
        with self.assertRaisesRegex(ModbusError,"exception 0x02"):
            bus.read_registers(3,3,12,2)

    def test_missing_slave_no_response(self):
        cfg=json.loads((ROOT/"config.json").read_text())
        bus=RTUConnection(cfg["serial"])
        bus.serial=FakeSerial({},valid_slave=3)
        with self.assertRaisesRegex(ModbusError,"no response"):
            bus.read_registers(2,3,4,2)

    def test_blocks_and_validate(self):
        self.assertEqual(register_blocks([0,2,12,14,44,84,86]),[(0,4),(12,4),(44,2),(84,4)])
        cfg=json.loads((ROOT/"config.json").read_text())
        validate_config(cfg)
        cfg["meters"]["dc_charging"]["slave_id"]=cfg["meters"]["ac_load"]["slave_id"]
        with self.assertRaisesRegex(ValueError,"UNIQUE"):
            validate_config(cfg)

    def test_no_write_operations(self):
        cfg=json.loads((ROOT/"config.json").read_text())
        m=cfg["meters"]["dc_discharging"]
        bank={}
        for name,n in (("kwh_whole",0),("kwh_fraction",.5),("voltage",12),
                       ("current",-5),("power",-60),("power_unit",0)):
            put_float(bank,m["registers"][name],n,m["float_layout"])
        bus=RTUConnection(cfg["serial"])
        bus.serial=FakeSerial(bank,valid_slave=m["slave_id"])
        reading=read_meter(bus,"dc_discharging",m)
        self.assertAlmostEqual(reading["power_kw"],-0.06)
        self.assertTrue(all(frame[1] in (3,4) for frame in bus.serial.sent))

if __name__=="__main__": unittest.main()
