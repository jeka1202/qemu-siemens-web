#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Extend existing E-Gold TPU, after egold/tpu/apply_tpu.py."""
from pathlib import Path
import shutil,sys
root=Path(sys.argv[1])
dst=root/"hw/ifx16/tpu/pmb7850_tpu.c"
assert dst.is_file()
shutil.copyfile(Path(__file__).with_name("pmb7850_tpu.c"),dst)
p=root/"hw/ifx16/soc/chips.c"
s=p.read_text()
a="    { 0x46, 0xE046 }, { 0x48, 0xE048 }, { 0x60, 0xE060 },"
assert s.count(a)==1
s=s.replace(a,a+"\n    { 0x40, 0xE040 }, { 0x42, 0xE042 }, { 0x400, 0xE400 },",1)
p.write_text(s)
