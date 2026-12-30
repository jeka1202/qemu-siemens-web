#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Apply optional measured TPU timer/RAM subset only to experimental QEMU."""
from pathlib import Path
import shutil
import sys
root=Path(sys.argv[1])
target=root/"hw/ifx16/tpu"
target.mkdir(exist_ok=True)
shutil.copyfile(Path(__file__).with_name("pmb7850_tpu.c"),target/"pmb7850_tpu.c")
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("hw/ifx16/meson.build","  'mod.c',","  'mod.c',\n  'tpu/pmb7850_tpu.c',")
edit("hw/ifx16/soc/chips.c",
     "static const C166ChipModule pmb7850_modules[] = {",
     """static const C166ChipMmio pmb7850_tpu_mmio[] = {
    { 0x22, 0xE022 }, { 0x34, 0xE034 }, { 0x40, 0xE040 },
    { 0x42, 0xE042 }, { 0x46, 0xE046 }, { 0x48, 0xE048 },
    { 0x60, 0xE060 }, { 0x400, 0xE400 },
};
static const C166ChipModule pmb7850_modules[] = {
    { "TPU", "pmb7850-tpu", "", pmb7850_tpu_mmio, ARRAY_SIZE(pmb7850_tpu_mmio), NULL, 0 },""")
