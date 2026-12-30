# SPDX-License-Identifier: MIT
"""End-to-end actual instruction execution over shared RAM.
All addresses, input data and interrupt signals are synthetic fixtures.
"""
import unittest
from core import Core, WordMemory, ExecutionFault, IE
from host_bridge import SharedWords,DSPDataBus,HostWordPort

class HostBridgeTests(unittest.TestCase):
    def test_host_dsp_round_trip(self):
        shared=SharedWords([0]*512)
        host=HostWordPort(shared)
        local=WordMemory({0x100:0})
        bus=DSPDataBus(local,shared,0x2000)
        # LPG 0x20; MOV [0x10],A0L; ADD #1,A0; MOV A0L,[0x11].
        program=WordMemory(dict(enumerate([0x0420,0x7210,0xc601,0x3811])),False)
        dsp=Core(program,bus)
        host.write(0x10,41)
        self.assertEqual(host.read(0x11),0)
        for _ in range(4): dsp.step()
        self.assertEqual(host.read(0x11),42)
        self.assertEqual(host.read(0x10),41)
        self.assertEqual(dsp.cycles,4)
        # Change the real input; rerun only the machine program.
        host.write(0x10,1234)
        dsp.pc=1
        for _ in range(3): dsp.step()
        self.assertEqual(host.read(0x11),1235)
        self.assertEqual(local.words,{0x100:0})
        self.assertEqual(program.words,dict(enumerate([0x0420,0x7210,0xc601,0x3811])))

    def test_word_mapping_bounds_and_local_isolation(self):
        shared=SharedWords([0]*512)
        host=HostWordPort(shared)
        bus=DSPDataBus(WordMemory({0x100:0x1234}),shared,0x2200)
        host.write(511,0x12345)
        self.assertEqual(bus.read(0x23ff),0x2345)
        bus.write(0x2200,0xabcd)
        self.assertEqual(host.read(0),0xabcd)
        self.assertEqual(bus.read(0x100),0x1234)
        for offset in (-1,512):
            with self.assertRaises(ExecutionFault): host.read(offset)
            with self.assertRaises(ExecutionFault): host.write(offset,0)
        with self.assertRaises(ExecutionFault): bus.read(0x2400)
        with self.assertRaises(ValueError):DSPDataBus(WordMemory({0x2200:0}),shared,0x2200)
        with self.assertRaises(ValueError):DSPDataBus(WordMemory(),shared,0xff00)
        with self.assertRaises(ValueError):SharedWords([0]*511)

if __name__=="__main__": unittest.main()
