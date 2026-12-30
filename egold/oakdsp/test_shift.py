# SPDX-License-Identifier: MIT
"""Actual instruction-word tests for the barrel shifter and bit tests."""
import unittest
from core import Core, WordMemory, UnsupportedInstruction
from alu import MASK36,SIGN36,Z,M,N,V,C,E,L,R,exponent,shift

def machine(words,data=None):
    return Core(WordMemory(dict(enumerate(words)),False),WordMemory(data or {}))

class ShiftBitTests(unittest.TestCase):
    def test_shifter_boundaries(self):
        value,flags=shift(0,SIGN36-1,1)
        self.assertEqual(value,MASK36-1)
        self.assertTrue(flags&V and flags&L)
        value,flags=shift(V|L,MASK36,-36)
        self.assertEqual(value,MASK36)
        self.assertEqual(flags&(V|C|L),C|L)
        value,flags=shift(V,MASK36,-36,True)
        self.assertEqual(value,0)
        self.assertEqual(flags&(V|C|Z),V|C|Z)
        self.assertEqual(shift(C|V,1,0)[1]&(C|V),0)

    def test_shift_opcodes_and_conditional(self):
        # SHR A0, ROL A0, SHFI A0,B1,+1, SHFC A0,A1,EQ.
        cpu=machine([0x6700,0x6750,0x9ac1,0xdae1,0xdae0])
        cpu.put_acc("A0",MASK36)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),MASK36)
        self.assertTrue(cpu.st0&C)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),MASK36)
        cpu.step()
        self.assertEqual(cpu.accumulator("B1"),MASK36-1)
        self.assertEqual(cpu.accumulator("A0"),MASK36)
        cpu.write_reg("SV",0xffff)
        cpu.step()
        self.assertEqual(cpu.accumulator("A1"),0)
        cpu.step()
        self.assertEqual(cpu.accumulator("A1"),MASK36)
        cpu=machine([0x6700])
        cpu.write_reg("ST2",0x80)
        cpu.put_acc("A0",SIGN36)
        cpu.st0|=V
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),SIGN36>>1)
        self.assertTrue(cpu.st0&V)

    def test_move_shift_and_exponent(self):
        # EXP R0 -> SV; MOVS R0,A0; MOVSI R0,A0,+2.
        cpu=machine([0x9440,0x0140,0x40c2])
        cpu.write_reg("R0",0x0800)
        cpu.st0=V|C
        cpu.step()
        self.assertEqual(cpu.reg("SV"),3)
        self.assertEqual(cpu.st0,V|C)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),0x4000)
        cpu.write_reg("R0",0xfffe)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),(-8)&MASK36)
        self.assertEqual(exponent(0x08000000),3)
        self.assertEqual(exponent(0xc80000000),-3)
        self.assertEqual(exponent(0x40000000),0)

    def test_norm_pointer_until_normalized(self):
        cpu=machine([0x94c8,0x94c8,0x94c8])
        cpu.write_reg("R0",0xfffe)
        cpu.put_acc("A0",0x10000000)
        cpu.step()
        self.assertEqual((cpu.accumulator("A0"),cpu.reg("R0")),(0x20000000,0xffff))
        self.assertFalse(cpu.st0&N)
        cpu.step()
        self.assertEqual((cpu.accumulator("A0"),cpu.reg("R0")),(0x40000000,0))
        self.assertEqual(cpu.st0&(N|R),N|R)
        cpu.step()
        self.assertEqual((cpu.accumulator("A0"),cpu.reg("R0"),cpu.cycles),(0x40000000,0,6))

    def test_masks_and_single_bit(self):
        # ALM mask A0L, ALB immediate, then single bit on memory.
        cpu=machine([0xa812,0xaa12,0xe912,0x0001,0xeb12,0x000a,0xf312,0x931a],{0x12:0x000a})
        cpu.put_acc("A0",0x000a)
        cpu.st0|=C|M
        for expected in (False,True,True,True,True,True):
            cpu.step()
            self.assertEqual(bool(cpu.st0&Z),expected)
            self.assertEqual(cpu.st0&(C|M),C|M)
        self.assertEqual(cpu.data.words,{0x12:0x000a})
        self.assertEqual(cpu.accumulator("A0"),0x000a)
        # Read an actual accumulator half, not the saturated value.
        cpu=machine([0x901a])
        cpu.put_acc("A0",0x80000000)
        cpu.step()
        self.assertFalse(cpu.st0&Z)

    def test_calla_and_return(self):
        cpu=machine([0xd480,0x0000,0x4580],{0xff:0})
        cpu.write_reg("SP",0x100)
        cpu.put_acc("A0",2)
        cpu.step()
        self.assertEqual((cpu.pc,cpu.reg("SP"),cpu.data.read(0xff)),(2,0xff,1))
        cpu.step()
        self.assertEqual((cpu.pc,cpu.reg("SP"),cpu.cycles),(1,0x100,6))

    def test_invalid_shift_count_is_not_guessed(self):
        cpu=machine([0x0140])
        cpu.write_reg("SV",37)
        cpu.write_reg("R0",8)
        with self.assertRaises(UnsupportedInstruction): cpu.step()
        self.assertEqual((cpu.pc,cpu.cycles,cpu.accumulator("A0")),(0,0,0))

if __name__=="__main__": unittest.main()
