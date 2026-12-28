#!/usr/bin/env python3
"""Add PMB7850 polled C60 keypad input and output latch."""
import argparse
from pathlib import Path
def apply(root):
    c=root/"hw/ifx16/soc/chips.c";m=root/"hw/ifx16/meson.build"
    s=c.read_text();t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    s=s.replace(a,"static const C166ChipMmio pmb7850_keypad_mmio[] = {\n    { 0x1a, 0xEF1A }, { 0x1c, 0xEF1C },\n};\n"+a+'\n    { "KEYPAD", "pmb7850-keypad", "", pmb7850_keypad_mmio, ARRAY_SIZE(pmb7850_keypad_mmio), NULL, 0 },')
    a="  'cgu/cgu.c', 'cgu/regs.c',";assert t.count(a)==1;t=t.replace(a,a+"\n  'keypad/pmb7850_keypad.c',")
    dst=root/"hw/ifx16/keypad/pmb7850_keypad.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_keypad.c").read_text())
    c.write_text(s);m.write_text(t)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
