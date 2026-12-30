# SPDX-License-Identifier: MIT
"""Synthetic verification of the portable Oak decoder/execution subset."""
import unittest
from collections import Counter
from decoder import decode, decode_le, DecodeError, TruncatedInstruction
from decode_table import ROWS
from core import Core, WordMemory, ExecutionFault, UnsupportedInstruction, Z, IE

class DecoderTests(unittest.TestCase):
    def test_reference_encodings(self):
        # Independent Atmel AT75C DSP Subsystem Table 7 encodings; no phone ROM.
        for word,name in [(0x0000,"nop"),(0x4380,"eint"),(0x43c0,"dint"),
                          (0x0020,"trap"),(0x04ab,"lpg"),(0x4580,"ret"),
                          (0x09ff,"rets"),(0x4d83,"load")]:
            with self.subTest(word=word):
                self.assertEqual(decode(word).mnemonic,name)
        i=decode(0x41c0,0x1234)
        self.assertEqual((i.mnemonic,i.words,i.operands[0].value),("call",2,0x1234))
        i=decode(0x4181,0x3456)
        self.assertEqual((i.mnemonic,i.condition,i.operands[0].value),("br",1,0x3456))
        i=decode(0x57e0,pc=0x8000)
        self.assertEqual((i.mnemonic,i.operands[0].value),("brr",0x7fff))
        self.assertRaises(TruncatedInstruction,decode,0x41c0)
        self.assertRaises(TruncatedInstruction,decode_le,b'\xc0\x41')
        self.assertEqual(decode_le(b'\xc0\x41\x34\x12'),decode(0x41c0,0x1234))

    def test_operand_words(self):
        i=decode(0x5e0d,0x0100)
        self.assertEqual((i.mnemonic,i.words,i.operands[0].value,i.operands[1].reg),
                         ("mov",2,0x100,"SP"))
        i=decode(0x2012)
        self.assertEqual((i.operands[0].reg,i.operands[1].kind,i.operands[1].value),
                         ("R0","data-page",0x12))
        i=decode(0x6412)
        self.assertEqual((i.operands[0].value,i.operands[1].reg),(0x12,"R1"))

    def test_all_first_words(self):
        self.assertEqual(len(ROWS),124)
        counts=Counter()
        for w in range(65536):
            try:
                insn=decode(w,0x4321,pc=0x4000)
                self.assertIn(insn.words,(1,2))
                self.assertTrue(insn.mnemonic)
                counts["decoded"]+=1
                counts[f"words-{insn.words}"]+=1
            except DecodeError:
                counts["unrecognized"]+=1
        self.assertEqual(counts["decoded"]+counts["unrecognized"],65536)
        self.assertGreater(counts["decoded"],50000)
        self.assertGreater(counts["unrecognized"],0)
        print("Decoder word-space:",dict(counts))

class CoreTests(unittest.TestCase):
    def test_real_oak_instruction_sequence(self):
        program={0:0x5e0d,1:0x100,2:0x23ff,3:0x0402,
                 4:0x2012,5:0x6412,6:0x41c0,7:9,8:0x43c0,
                 9:0x4380,10:0x4580}
        core=Core(WordMemory(program,writable=False),WordMemory({0xff:0,0x212:0}))
        path=[]
        for _ in range(9):
            path.append(core.pc)
            core.step()
        self.assertEqual(path,[0,2,3,4,5,6,9,10,8])
        self.assertEqual(core.reg("R0"),0xffff)
        self.assertEqual(core.reg("R1"),0xffff)
        self.assertEqual(core.data.read(0x212),0xffff)
        self.assertEqual(core.data.read(0xff),8)
        self.assertEqual(core.reg("SP"),0x100)
        self.assertEqual(core.pc,9)
        self.assertEqual(core.st0 & IE,0)
        self.assertEqual(core.cycles,14)
        self.assertEqual(core.program.words,program)

    def test_conditional_jump_and_cycles(self):
        for zero,pc,ticks in [(False,2,2),(True,5,3)]:
            cpu=Core(WordMemory({0:0x4181,1:5},False),WordMemory({}))
            if zero: cpu.st0 |= Z
            cpu.step()
            self.assertEqual((cpu.pc,cpu.cycles),(pc,ticks))

    def test_unimplemented_and_missing_rom_never_succeed(self):
        cpu=Core(WordMemory({0:0x0020},False),WordMemory({}))
        state=cpu.regs.copy()
        with self.assertRaises(UnsupportedInstruction):cpu.step()
        self.assertEqual((cpu.pc,cpu.cycles,cpu.regs),(0,0,state))
        cpu.pc=1
        with self.assertRaises(ExecutionFault):cpu.step()
        self.assertEqual((cpu.pc,cpu.cycles),(1,0))
        cpu=Core(WordMemory({0:0x41c0},False),WordMemory({}))
        with self.assertRaises(ExecutionFault):cpu.step()
        self.assertEqual((cpu.pc,cpu.cycles),(0,0))

if __name__=="__main__":
    unittest.main()
