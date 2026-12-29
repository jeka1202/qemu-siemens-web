#!/usr/bin/env python3
"""Extend previously applied CAPCOM1 CC7 module with documented timers."""
import argparse
from pathlib import Path
def apply(root):
    f=root/"hw/ifx16/soc/chips.c";s=f.read_text()
    a="    { 0x0000, 0xFE8E }, /* CC7 data register */"
    assert s.count(a)==1
    s=s.replace(a,a+"\n    { 0x0002, 0xFE50 }, { 0x0004, 0xFE52 },\n    { 0x0006, 0xFE54 }, { 0x0008, 0xFE56 },\n    { 0x000A, 0xFF50 }, { 0x000C, 0xFF52 }, { 0x000E, 0xFF54 },")
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1;s=s.replace(a,"static const int pmb7850_capcom1_irqs[] = { 32, 33 };\n"+a)
    a='{ "CAPCOM1", "pmb7850-capcom1", "", pmb7850_capcom1_mmio, ARRAY_SIZE(pmb7850_capcom1_mmio), NULL, 0 }'
    assert s.count(a)==1;s=s.replace(a,'{ "CAPCOM1", "pmb7850-capcom1", "FCPU", pmb7850_capcom1_mmio, ARRAY_SIZE(pmb7850_capcom1_mmio), pmb7850_capcom1_irqs, ARRAY_SIZE(pmb7850_capcom1_irqs) }')
    f.write_text(s)
    header=(root/"include/hw/ifx16/mod.h").read_text()
    source="pmb7850_capcom1_prescaler.c" if "typedef struct Ifx16Prescaler" in header else "pmb7850_capcom1.c"
    (root/"hw/ifx16/capcom1/cc7.c").write_text(Path(__file__).with_name(source).read_text())
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
