#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""PMB7850-only optional no-card SIM model and measured IRQ mapping."""
from pathlib import Path
import shutil,sys
root=Path(sys.argv[1])
target=root/"hw/ifx16/sim"
target.mkdir(exist_ok=True)
shutil.copyfile(Path(__file__).with_name("pmb7850_sim.c"),target/"pmb7850_sim.c")
def edit(name,a,b):
    p=root/name;s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("hw/ifx16/meson.build","  'mod.c',","  'mod.c',\n  'sim/pmb7850_sim.c',")
a="static const C166ChipModule pmb7850_modules[] = {"
edit("hw/ifx16/soc/chips.c",a,
     """static const C166ChipMmio pmb7850_sim_mmio[] = {
    { 0x00, 0xEF50 }, { 0x02, 0xEF52 }, { 0x04, 0xEF54 },
    { 0x06, 0xEF56 }, { 0x08, 0xEF58 }, { 0x0A, 0xEF5A },
    { 0x0C, 0xEF5C }, { 0x0E, 0xEF5E }, { 0x10, 0xEF60 },
    { 0x12, 0xEF62 }, { 0x14, 0xEF64 }, { 0x16, 0xEF66 },
    { 0x1A, 0xEF6A }, { 0x1C, 0xEF6C },
};
static const int pmb7850_sim_irqs[] = { 68, 69 };
"""+a+"""
    { "SIM", "pmb7850-sim", "", pmb7850_sim_mmio, ARRAY_SIZE(pmb7850_sim_mmio), pmb7850_sim_irqs, ARRAY_SIZE(pmb7850_sim_irqs) },""")
