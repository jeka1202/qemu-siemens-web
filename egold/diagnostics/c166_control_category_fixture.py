#!/usr/bin/env python3
"""Limited first-instruction category fixture for C166 *synthetic* code.
Based on pinned upstream target/c166/insn.decode and translate.c.
It does not disassemble arbitrary firmware or recover stack/data/operands.
An opcode match alone is not proof of an executed edge.
"""
import unittest

# First byte of a C166 little-endian instruction word.
# Conditional fields and actual targets are intentionally not decoded.
KINDS={
    0xca:("CALLA",4),0xab:("CALLI",2),0xbb:("CALLR",2),
    0xda:("CALLS",4),0xe2:("PCALL",4),
    0xcb:("RET",2),0xdb:("RETS",2),0xeb:("RETP",2),0xfb:("RETI",2),
    0xea:("JMPA",4),0x9c:("JMPI",2),0xfa:("JMPS",4),
}

def first_category(code):
    if len(code)<2:return {"kind":"truncated","length":None}
    op=code[0]
    item=("JMPR",2) if op&0x0f==0x0d else KINDS.get(op)
    if item is None:return {"kind":"not_covered","length":None}
    kind,n=item
    if len(code)<n:return {"kind":"truncated","length":None}
    return {"kind":kind,"length":n}

class Synthetic(unittest.TestCase):
    def test_calls(self):
        for code,kind,n in ((b"\xca\x00\x00\x10","CALLA",4),
                            (b"\xab\x00","CALLI",2),(b"\xbb\x00","CALLR",2),
                            (b"\xda\x90\x00\x10","CALLS",4),(b"\xe2\x00\x00\x10","PCALL",4)):
            self.assertEqual(first_category(code),{"kind":kind,"length":n})
    def test_returns(self):
        for op,k in ((0xcb,"RET"),(0xdb,"RETS"),(0xeb,"RETP"),(0xfb,"RETI")):
            self.assertEqual(first_category(bytes((op,0))),{"kind":k,"length":2})
    def test_jumps(self):
        for code,k,n in ((b"\xea\x00\x10\x00","JMPA",4),(b"\x9c\x00","JMPI",2),
                          (b"\xfa\x90\x00\x10","JMPS",4),(b"\x0d\xfe","JMPR",2),
                          (b"\x3d\x02","JMPR",2)):
            self.assertEqual(first_category(code),{"kind":k,"length":n})
    def test_negative(self):
        self.assertEqual(first_category(b"\xda\x90"),{"kind":"truncated","length":None})
        self.assertEqual(first_category(b"\xe0\x00"),{"kind":"not_covered","length":None})
        self.assertEqual(first_category(b"\xcb"),{"kind":"truncated","length":None})

if __name__=="__main__":unittest.main()
