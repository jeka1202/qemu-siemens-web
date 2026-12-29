#!/usr/bin/env python3
"""Prepare copies of physical ISA fixtures for the measured internal RAM mirror.
Old fixture code at F300 overlaps FA00-FDFF through the authentic mirror.
Put only the synthetic instruction snippets in on-chip SRAM 0x40000.
Input/output, expected golden results, and original scripts stay unchanged.
"""
from pathlib import Path
base=Path(__file__).parent
for name in ("test_isa_golden_rr.py","test_isa_golden_arith.py","test_isa_golden_move.py"):
    s=(base/name).read_text()
    assert s.count("0xf300+4*i")==1
    assert s.count("assert max(addresses.values())+4<0xfa00")==1
    anchor="                addresses={"
    assert s.count(anchor)==1
    # Ensure SRAM overlay is enabled before QTest writes code.
    s=s.replace(anchor,"                reg(0x21,0x1680)\n"+anchor)
    s=s.replace("0xf300+4*i","0x40000+4*i")
    s=s.replace("assert max(addresses.values())+4<0xfa00","assert max(addresses.values())+4<0x50000")
    (base/("onchip_"+name)).write_text(s)
