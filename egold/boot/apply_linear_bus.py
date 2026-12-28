#!/usr/bin/env python3
"""EXPERIMENTAL linear A22/A23 bus hypothesis for a C60 logical fullflash.

The upstream pins expose A0..A21 only. The SoC manual says A22/A23
are alternate functions of other pads, not dedicated pins. For a
diagnostic C60 boot trial expose them as virtual linear bus nets; do
not use this as electrical evidence or overwrite the real board file.
"""
import argparse
from pathlib import Path

def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Pinned source anchor missing/ambiguous: " + repr(old))
    return source.replace(old, new, 1)

def apply(root):
    ebu = root / "hw/ifx16/ebu/ebu.c"
    chips = root / "hw/ifx16/soc/chips.c"
    ebu_src = ebu.read_text(encoding="utf-8")
    chip_src = chips.read_text(encoding="utf-8")
    ebu_src = once(ebu_src, "#define EBU_ADDRESS_LINES 22",
                   "#define EBU_ADDRESS_LINES 24 /* experimental linear A22/A23 */")
    ebu_src = once(ebu_src, '        "A16", "A17", "A18", "A19", "A20", "A21",',
                   '        "A16", "A17", "A18", "A19", "A20", "A21", "A22", "A23",')
    chip_src = once(chip_src, '    { "A21",        "EBU",  "A21" },',
                    '    { "A21",        "EBU",  "A21" },\n'
                    '    { "A22",        "EBU",  "A22" }, /* virtual diagnostic net */\n'
                    '    { "A23",        "EBU",  "A23" }, /* virtual diagnostic net */')
    ebu.write_text(ebu_src, encoding="utf-8")
    chips.write_text(chip_src, encoding="utf-8")
    print("Enabled experimental linear 24-bit EBU, original upstream board remains unchanged")

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu",type=Path)
    apply(p.parse_args().qemu)
