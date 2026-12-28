#!/usr/bin/env python3
"""Add experimental PMB7850 TWI MMIO, confirmed by C60 firmware trace."""
import argparse
from pathlib import Path
def apply(root):
    c=root/"hw/ifx16/soc/chips.c"; m=root/"hw/ifx16/meson.build"
    s=c.read_text(); t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    regs=[(0x12,0xec12),(0x14,0xec14),(0x16,0xec16)]+[(0x80+2*i,0xec80+2*i) for i in range(64)]
    defn="static const C166ChipMmio pmb7850_twi_mmio[] = {\n"+''.join(f"    {{ 0x{x:02x}, 0x{y:04X} }},\n" for x,y in regs)+"};\n"
    s=s.replace(a,defn+a+'\n    { "TWI", "pmb7850-twi", "", pmb7850_twi_mmio, ARRAY_SIZE(pmb7850_twi_mmio), NULL, 0 },')
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    assert t.count(a)==1;t=t.replace(a,a+"\n  'twi/pmb7850_twi.c',")
    dst=root/"hw/ifx16/twi/pmb7850_twi.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_twi.c").read_text())
    c.write_text(s);m.write_text(t)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
