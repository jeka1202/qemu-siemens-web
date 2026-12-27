import unittest
import tempfile
from pathlib import Path
from openc166 import sim
from probe import logical_image, board, probe, MIB, LIMIT

class Tests(unittest.TestCase):
    def test_logical_mapping(self):
        raw = bytes([0x5a]) * (14*MIB)
        image, base = logical_image(raw)
        self.assertEqual(base,2*MIB)
        self.assertEqual(len(image),LIMIT)
        self.assertEqual(image[:2*MIB],b"\xff"*(2*MIB))
        self.assertEqual(image[base:],raw)
        with self.assertRaises(ValueError):
            logical_image(b"test")
    def test_native_cpu_instruction(self):
        # C166 MOV R0,#1234h; ADD R0,#1 (assembled in CI smoke command if desired).
        # Hex E6 F0 34 12 is the documented immediate MOV form.
        with sim.Simulator(bytes.fromhex("E6 F0 34 12"),board="c167") as cpu:
            result=cpu.step()
            self.assertEqual(cpu.r[0],0x1234)
            self.assertEqual(cpu.instructions,1)
            self.assertEqual(cpu.pc,4)
    def test_board_entrypoint(self):
        code=bytes.fromhex("E6 F0 34 12")
        image=bytearray(b"\xff"*LIMIT)
        image[0x200000:0x200008]=code+code
        result=probe(bytes(image),"C60",0x200000,1)
        self.assertEqual(result["instructions"],1,result)
        self.assertEqual(result["pc"],"0x200004",result)
    def test_ram_window(self):
        # MOV R0,#1234 and MOV [0],R0: use direct test of the mapped bus
        image=bytearray(b"\xff"*LIMIT)
        image[0x200000:0x200008]=bytes.fromhex("E6 F0 34 12 E6 F0 34 12")
        r=probe(bytes(image),"C60",0x200000,1,low_ram=True)
        self.assertEqual(r["instructions"],1,r)
        self.assertEqual(r["pc"],"0x200004",r)
        self.assertTrue(r["low_ram_hypothesis"])
    def test_irom_reset_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            rom=Path(directory)/"boot.bin"
            rom.write_bytes(bytes.fromhex("E6 F0 34 12 E6 F0 34 12"))
            r=probe(b"\xff"*LIMIT,"C60",0,1,low_ram=True,irom=rom)
            self.assertEqual(r["instructions"],1,r)
            self.assertEqual(r["pc"],"0x4",r)
            self.assertTrue(r["experimental_irom"])
    def test_empty_entry_not_executed(self):
        r=probe(b"\xff"*LIMIT,"M55",0x800000,10)
        self.assertEqual(r["status"],"empty-entry")

if __name__=="__main__": unittest.main()
