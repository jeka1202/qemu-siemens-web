# SPDX-License-Identifier: MIT
"""Independent machine instruction fixtures for the Oak arithmetic unit."""
import unittest
from decoder import decode
from core import Core, WordMemory, UnsupportedInstruction
from alu import MASK36, SIGN36, Z,M,N,V,C,E,L,SAT,addsub,accumulator_bus,result_flags

def machine(words, data=None):
    return Core(WordMemory(dict(enumerate(words)),False),WordMemory(data or {}))

class AluTests(unittest.TestCase):
    def test_36bit_edges(self):
        value,flags=addsub(0,SIGN36-1,1)
        self.assertEqual(value,SIGN36)
        self.assertEqual(flags&(M|V|C|L|E),M|V|L|E)
        value,flags=addsub(flags,MASK36,1)
        self.assertEqual(value,0)
        self.assertEqual(flags&(Z|N|V|C|L),Z|N|C|L)
        value,flags=addsub(0,0,1,True)
        self.assertEqual((value,flags&(M|V|C|E|N)),(MASK36,M|C))
        self.assertEqual(result_flags(0x40000000)&(N|E),N)
        self.assertEqual(result_flags(0x80000000)&(N|E),E)
        self.assertEqual(result_flags((-0x80000000)&MASK36)&(N|E),N)
        self.assertEqual(accumulator_bus(0x80000000,True,False),(0x7fff,True))
        self.assertEqual(accumulator_bus(0x80000000,False,False),(0xffff,True))
        self.assertEqual(accumulator_bus(0x80000000,True,True),(0x8000,False))

    def test_accumulator_words_and_comparison(self):
        # MOV #0xff,A0H; MOV #0xff,A0L; ADD #1,A0; CMP #0x100 via long operand.
        cpu=machine([0x25ff,0x21ff,0xc601,0x8cc0,0x0100,0xce01])
        cpu.step();self.assertEqual(cpu.accumulator("A0"),(-0x10000)&MASK36)
        self.assertEqual(cpu.st0>>12,15)
        cpu.step();self.assertEqual(cpu.accumulator("A0"),0xff)
        self.assertEqual(cpu.st0>>12,0)
        cpu.step();self.assertEqual(cpu.accumulator("A0"),0x100)
        cpu.step();self.assertEqual(cpu.accumulator("A0"),0x100)
        self.assertTrue(cpu.st0&Z)
        cpu.step();self.assertEqual(cpu.accumulator("A0"),0xff)

    def test_conditional_modify_and_short_and(self):
        cpu=machine([0xc200,0x67d1,0x67e1,0x6762])
        cpu.put_acc("A0",0xf1234)
        cpu.step()
        # Low-byte AND result is zero, but stored high byte survives.
        self.assertEqual(cpu.accumulator("A0"),0x1200)
        self.assertTrue(cpu.st0&Z)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),0x1201)
        self.assertFalse(cpu.st0&Z)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),0x1201)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),0)
        self.assertTrue(cpu.st0&Z)

    def test_real_multiply_previous_product(self):
        # MPYI y,-2; MAC y,R0,A0 twice, then copy P through the product shifter.
        cpu=machine([0x08fe,0x8240,0x8240,0x4d82,0x5b0b])
        cpu.regs["Y"]=3
        cpu.regs["R0"]=4
        cpu.step()
        self.assertEqual(cpu.product,(-6)&0xffffffff)
        self.assertEqual(cpu.reg("X"),0xfffe)
        self.assertEqual(cpu.accumulator("A0"),0)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),(-6)&MASK36)
        self.assertEqual(cpu.product,12)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),6)
        self.assertEqual(cpu.product,12)
        cpu.step()
        self.assertEqual((cpu.st1>>10)&3,2)
        cpu.step()
        self.assertEqual(cpu.accumulator("A0"),24)
        self.assertEqual(cpu.product,12)
        self.assertEqual(cpu.cycles,5)

    def test_saturation_and_lim(self):
        cpu=machine([0x581c,0x581a,0x49c0])
        cpu.put_acc("A0",0x80000000)
        cpu.step();self.assertEqual(cpu.reg("R0"),0x7fff)
        self.assertEqual(cpu.accumulator("A0"),0x80000000)
        self.assertTrue(cpu.st0&L)
        cpu.step();self.assertEqual(cpu.reg("R0"),0xffff)
        self.assertEqual(cpu.accumulator("A0"),0x80000000)
        cpu.step();self.assertEqual(cpu.accumulator("A0"),0x7fffffff)
        self.assertFalse(cpu.st0&E)
        cpu=machine([0x581c])
        cpu.st0|=SAT
        cpu.put_acc("A0",0x80000000)
        cpu.step()
        self.assertEqual(cpu.reg("R0"),0x8000)
        self.assertFalse(cpu.st0&L)

    def test_unmapped_and_unsupported_leave_state(self):
        # ALM register arithmetic requires actual readable word data;
        # the external user-defined register EXT0 is not modeled.
        cpu=machine([0x86b4])
        self.assertEqual(decode(0x86b4).mnemonic,"add")
        cpu.put_acc("A0",7)
        with self.assertRaises(UnsupportedInstruction):cpu.step()
        self.assertEqual((cpu.pc,cpu.cycles,cpu.accumulator("A0")),(0,0,7))

if __name__=="__main__":
    unittest.main()
