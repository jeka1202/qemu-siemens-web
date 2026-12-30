# SPDX-License-Identifier: MIT
"""Documented address modifiers, program RAM transfers and IRQ reference tests."""
import unittest
from core import Core,WordMemory,ExecutionFault,UnsupportedInstruction,IE,R
from daau import modify
from decoder import decode

class AddressTests(unittest.TestCase):
    def test_vendor_modulo_examples(self):
        def seq(start,step,limit,n):
            cfg=(limit<<7)|(step&127)
            result=[start]
            for _ in range(n-1): result.append(modify(result[-1],3,cfg,True))
            return result
        self.assertEqual(seq(0x10,1,6,9),[0x10,0x11,0x12,0x13,0x14,0x15,0x16,0x10,0x11])
        self.assertEqual(seq(0x10,2,6,6),[0x10,0x12,0x14,0x16,0x10,0x12])
        self.assertEqual(seq(0x16,-3,6,5),[0x16,0x13,0x10,0x16,0x13])
        self.assertEqual(seq(0x10,3,5,10),[0x10,0x13,0x16,0x11,0x14,0x17,0x12,0x15,0x10,0x13])
        self.assertEqual(modify(0xffff,1,0,False),0)
        self.assertEqual(modify(0x120,3,0x7f,False),0x11f)

    def test_real_postincrement_and_fault_atomicity(self):
        cpu=Core(WordMemory({0:0x1c48,1:0x1848,2:0x1848},False),WordMemory({0x10:0x1234,0x11:0}))
        cpu.regs["R0"]=0x10
        cpu.step()
        self.assertEqual((cpu.reg("R2"),cpu.reg("R0")),(0x1234,0x11))
        cpu.step()
        self.assertEqual((cpu.data.read(0x11),cpu.reg("R0")),(0x1234,0x12))
        with self.assertRaises(ExecutionFault):cpu.step()
        self.assertEqual((cpu.pc,cpu.reg("R0")),(2,0x12))

    def test_load_config_modr_and_banke(self):
        cpu=Core(WordMemory({0:0x0206,1:0xdb82,2:0x0098,3:0x00a8,4:0x4b85},False),WordMemory({}))
        cpu.regs["R0"]=0x16
        cpu.st2|=1 # modulo enable R0
        cpu.step();cpu.step()
        self.assertEqual(cpu.reg("CFGI"),(6<<7)|2)
        cpu.step()
        self.assertEqual(cpu.reg("R0"),0x10)
        cpu.step()
        self.assertEqual(cpu.reg("R0"),0x11) # MODR dmod bypasses modulo
        cpu.regs["R1"]=0x1122
        cpu.alternate["R1"]=0x3344
        cpu.alternate["CFGI"]=0x4567
        cpu.step()
        self.assertEqual((cpu.reg("R1"),cpu.reg("CFGI")),(0x3344,0x4567))
        self.assertEqual(cpu.alternate["R1"],0x1122)
        z=Core(WordMemory({0:0x0090},False),WordMemory({}))
        z.regs["R0"]=1
        z.step()
        self.assertEqual(z.reg("R0"),0)
        self.assertTrue(z.st0&R)

    def test_program_data_separation_and_explicit_ram(self):
        program={0:0x0042,1:0x5fa8,2:0x06ac,0x100:0xface,0x200:0}
        cpu=Core(WordMemory(program,True,{0x200}),WordMemory({0x100:0x1234,0x300:0}))
        cpu.put_acc("A0",0x100)
        cpu.step();self.assertEqual(cpu.reg("R2"),0xface)
        cpu.regs["R0"]=0x100;cpu.regs["R4"]=0x200
        cpu.step()
        self.assertEqual(cpu.program.read(0x200),0x1234)
        self.assertEqual((cpu.reg("R0"),cpu.reg("R4")),(0x101,0x201))
        cpu.regs["R4"]=0x200;cpu.regs["R1"]=0x300
        cpu.step()
        self.assertEqual(cpu.data.read(0x300),0x1234)
        self.assertEqual((cpu.reg("R4"),cpu.reg("R1")),(0x201,0x301))
        self.assertEqual(cpu.program.read(0x100),0xface)
        with self.assertRaises(ExecutionFault):cpu.program.write(0x100,0)
        self.assertEqual(cpu.program.read(0x100),0xface)

    def test_interrupt_priority_return_and_masked_pins(self):
        cpu=Core(WordMemory({6:0x45c0,14:0x45c0,22:0x45c0,0x100:0},False),WordMemory({0xff:0}))
        cpu.pc=0x100;cpu.regs["SP"]=0x100
        cpu.st0|=IE|0x0c  # IM0 and IM1
        cpu.st2|=0x40    # IM2
        for line in (2,1,0):cpu.set_irq(line,True)
        self.assertIsNone(cpu.accept_interrupt(False))
        for line,vector in ((0,6),(1,14),(2,22)):
            self.assertEqual(cpu.accept_interrupt(),line)
            self.assertEqual((cpu.pc,cpu.reg("SP"),cpu.data.read(0xff)),(vector,0xff,0x100))
            self.assertFalse(cpu.st0&IE)
            self.assertIsNone(cpu.accept_interrupt())
            cpu.set_irq(line,False)
            cpu.step()
            self.assertEqual((cpu.pc,cpu.reg("SP")),(0x100,0x100))
            self.assertTrue(cpu.st0&IE)
        self.assertIsNone(cpu.accept_interrupt())
        self.assertEqual(cpu.cycles,12)
        cpu.set_irq(0,True);cpu.write_reg("ST2",0xffff)
        self.assertEqual(cpu.st2,0x43ff)
        cpu.set_irq(0,False);self.assertEqual(cpu.st2,0x03ff)

if __name__=="__main__":
    unittest.main()
