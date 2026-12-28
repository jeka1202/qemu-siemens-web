#!/usr/bin/env python3
"""Install the E-Gold minimal TPU timing block in PMB7850 only."""
import argparse
from pathlib import Path

def apply(root):
    c=root/"hw/ifx16/soc/chips.c"
    m=root/"hw/ifx16/meson.build"
    s=c.read_text();t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    s=s.replace(a,"""static const C166ChipMmio pmb7850_tpu_mmio[] = {
    { 0x20, 0xE020 }, { 0x22, 0xE022 },
    { 0x24, 0xE024 }, { 0x26, 0xE026 },
    { 0x30, 0xE030 }, { 0x34, 0xE034 },
    { 0x46, 0xE046 }, { 0x48, 0xE048 }, { 0x60, 0xE060 },
};
static const int pmb7850_tpu_irqs[] = { 64, 65 };
"""+a+'''
    { "TPU", "pmb7850-tpu", "", pmb7850_tpu_mmio, ARRAY_SIZE(pmb7850_tpu_mmio), pmb7850_tpu_irqs, ARRAY_SIZE(pmb7850_tpu_irqs) },''')
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    assert t.count(a)==1
    t=t.replace(a,a+"\n  'tpu/pmb7850_tpu.c',")
    dst=root/"hw/ifx16/tpu/pmb7850_tpu.c"
    dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_tpu.c").read_text())
    c.write_text(s);m.write_text(t)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=Path)
    apply(p.parse_args().qemu)
