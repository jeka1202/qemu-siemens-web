# SPDX-License-Identifier: MIT
"""Machine-word hardware-loop and interrupt-context reference fixtures."""
import unittest
from core import Core,WordMemory,UnsupportedInstruction,IE,Z,M,N,V,C,E,L,R

def cpu(words,ram=None,pc=0):
    return Core(WordMemory(words,False),WordMemory(ram or {}),pc=pc)

class PCUTests(unittest.TestCase):
    def test_real_repeat(self):
        x=cpu({0:0x0c02,1:0x67d0,2:0})
        x.step()
        self.assertEqual(x.reg("REPC"),2)
        path=[]
        for _ in range(4):
            path.append(x.pc)
            x.step()
        self.assertEqual(path,[1,1,1,2])
        self.assertEqual((x.accumulator("A0"),x.cycles,x.reg("REPC")),(3,5,0))

    def test_nested_four_block_levels(self):
        x=cpu({0:0x5c01,1:15,2:0x5c01,3:13,4:0x5c01,5:11,6:0x5c01,7:9,
               8:0x67d0,9:0x67d0,10:0x77d0,11:0,12:0,13:0,14:0x77d0,15:0,16:0})
        max_depth=0
        for _ in range(200):
            if x.pc==16:break
            x.step()
            max_depth=max(max_depth,(x.reg("ICR")>>5)&7)
        self.assertEqual((x.pc,max_depth,x.accumulator("A0"),x.accumulator("A1")),(16,4,32,10))
        self.assertEqual((x.reg("ICR")&0xf0,x.reg("LC")),(0,0))

    def test_last_word_and_break(self):
        x=cpu({0:0x5c01,1:4,2:0,3:0x5e00,4:0x1234,5:0})
        path=[]
        for _ in range(5):
            path.append(x.pc);x.step()
        self.assertEqual(path,[0,2,3,2,3])
        self.assertEqual((x.pc,x.reg("R0"),x.reg("LC")),(5,0x1234,0))
        x=cpu({0:0x5c03,1:5,2:0x67d0,3:0xd3c0,4:0x67d0,5:0x67d0,6:0})
        x.step();x.step();x.step()
        self.assertEqual((x.pc,x.reg("LC"),x.reg("ICR")&0xf0),(4,3,0))
        x.step();x.step()
        self.assertEqual((x.pc,x.accumulator("A0")),(6,3))

    def test_clear_block_loop_via_icr(self):
        x=cpu({0:0x5c01,1:6,2:0x4f90,3:0,4:0,5:0,6:0,7:0})
        x.step()
        self.assertTrue(x.reg("ICR")&0x10)
        x.step()
        self.assertEqual((x.reg("ICR")&0xf0,x.reg("LC"),x.pc),(0,1,3))

    def test_interrupted_repeat_resumes_and_nesting(self):
        x=cpu({0x100:0x0c02,0x101:0x67d0,0x102:0,6:0x0c01,7:0x77d0,8:0x45c0},
              {0xff:0},0x100)
        x.regs["SP"]=0x100
        x.st0=IE|4
        x.set_irq(0,True)
        x.step()
        self.assertIsNone(x.accept_interrupt())
        x.step()
        self.assertEqual(x.accept_interrupt(),0)
        self.assertEqual(x.data.read(0xff),0x101)
        x.set_irq(0,False)
        x.step();x.step();x.step()
        self.assertEqual(x.accumulator("A1"),2)
        x.step()
        self.assertEqual(x.pc,0x101)
        x.step();x.step()
        self.assertEqual((x.accumulator("A0"),x.pc),(3,0x102))
        x.set_irq(0,True)
        self.assertIsNone(x.accept_interrupt())
        x.step()
        self.assertEqual(x.accept_interrupt(),0)

    def test_manual_context(self):
        x=cpu({0:0xd380,1:0x77d0,2:0xd390})
        x.put_acc("A1",0x111)
        x.put_acc("B1",0x222)
        x.st0=IE|V|L|Z
        x.st1=(2<<10)|0x11
        x.st2=0x21
        x.shadow_page=0x33
        x.step()
        self.assertEqual((x.accumulator("A1"),x.accumulator("B1"),x.st1&0xff),(0x222,0x111,0x33))
        x.step();x.step()
        self.assertEqual((x.accumulator("A1"),x.accumulator("B1"),x.st1&0xff),(0x111,0x223,0x11))
        self.assertEqual(x.st0&0xfff,IE|V|L|Z)
        self.assertEqual(x.shadow_page,0x33)
        self.assertIsNone(x.context_shadow)

    def test_auto_context_and_delayed_icr(self):
        x=cpu({0:0x4f82,1:0,2:0,6:0x77d0,7:0x45d0},{0xff:0})
        x.regs["SP"]=0x100
        x.st0=IE|4|Z|V
        x.st1=(3<<10)|0x42
        x.st2=0x40
        x.put_acc("A1",0x101)
        x.put_acc("B1",0x205)
        x.shadow_page=0x11
        x.step()
        self.assertEqual((x.reg("ICR")&15,x.icr_active),(2,0))
        x.step()
        self.assertEqual(x.icr_active,2)
        x.set_irq(0,True)
        self.assertEqual(x.accept_interrupt(),0)
        self.assertEqual((x.pc,x.accumulator("A1"),x.accumulator("B1"),x.st1&255),(6,0x205,0x101,0x11))
        self.assertFalse(x.st0&IE)
        x.set_irq(0,False)
        x.step();x.step()
        self.assertEqual((x.pc,x.accumulator("A1"),x.accumulator("B1"),x.st1&255),(2,0x101,0x206,0x42))
        self.assertEqual(x.st0&0xfff,IE|4|Z|V)
        self.assertEqual(x.reg("SP"),0x100)
        self.assertIsNone(x.context_shadow)

    def test_illegal_repeat_preserves_architecture(self):
        x=cpu({0:0x0c01,1:0x4180,2:10})
        with self.assertRaises(UnsupportedInstruction):x.step()
        self.assertEqual((x.pc,x.cycles,x.loops.repeat),(0,0,{}))

if __name__=="__main__":
    unittest.main()
