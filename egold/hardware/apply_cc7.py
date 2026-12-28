#!/usr/bin/env python3
"""Add only the documented CC7 data register to pinned PMB7850 QEMU.

No guessed F13C flags, capture/compare functionality or interrupts.
Sources: hwdb PMB7850 register map CC7=FE8E and Infineon C167CR table 8.
"""
import argparse
from pathlib import Path
def once(src, old, new):
    if src.count(old)!=1: raise RuntimeError(f"source anchor {old!r} missing or ambiguous")
    return src.replace(old,new,1)
def apply(qemu):
    chips=qemu/"hw/ifx16/soc/chips.c"
    meson=qemu/"hw/ifx16/meson.build"
    cs=chips.read_text(encoding="utf-8")
    ms=meson.read_text(encoding="utf-8")
    anchor="static const C166ChipModule pmb7850_modules[] = {"
    cs=once(cs,anchor,
            "static const C166ChipMmio pmb7850_capcom1_mmio[] = {\n"
            "    { 0x0000, 0xFE8E }, /* CC7 data register */\n};\n\n"
            +anchor+"\n"
            '    { "CAPCOM1", "pmb7850-capcom1", "", pmb7850_capcom1_mmio, ARRAY_SIZE(pmb7850_capcom1_mmio), NULL, 0 },')
    ms=once(ms,"  'cgu/cgu.c', 'cgu/regs.c',","  'cgu/cgu.c', 'cgu/regs.c',\n  'capcom1/cc7.c',")
    out=qemu/"hw/ifx16/capcom1/cc7.c"
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists(): raise RuntimeError("unexpected existing CC7 source")
    out.write_text(Path(__file__).with_name("capcom1_cc7.c").read_text(encoding="utf-8"),encoding="utf-8")
    chips.write_text(cs,encoding="utf-8");meson.write_text(ms,encoding="utf-8")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
