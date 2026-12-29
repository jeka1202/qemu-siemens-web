#!/usr/bin/env python3
"""Backport physically measured PMB7850 internal RAM mirror.
The C166S core maps F200-F5FF to FA00-FDFF, not independent RAM.
Reference: egold-dev 66e54f38d0848ab09c6fa367d3e821ccb8f2f22a
unit/cpu-memory/test.c (F200=FA00, F5FE=FDFE) and newer upstream
39bbb06f377ff44260f2769f627496239165f66e C166 IRAM code/data aliases.
Other C166 SoCs are unchanged. No firmware manipulation.
"""
from pathlib import Path
import argparse

def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("missing/ambiguous source anchor "+repr(a))
    return s.replace(a,b,1)

def apply(root):
    h=root/"target/c166/cpu.h"
    c=root/"target/c166/cpu.c"
    soc=root/"hw/ifx16/soc/soc.c"
    s=h.read_text()
    s=once(s,"    bool has_power_down;","    bool has_power_down;\n    bool pmb7850_iram;")
    s=once(s,"    MemoryRegion iram;","    MemoryRegion iram;\n    MemoryRegion iram_mirror;")
    h.write_text(s)
    s=c.read_text()
    a="    memory_region_add_subregion(&cpu->internal, C166_IRAM_BASE, &cpu->iram);"
    s=once(s,a,a+"""
    if (cpu->pmb7850_iram) {
        memory_region_init_alias(&cpu->iram_mirror, obj, "c166.core.iram-mirror",
            &cpu->iram_backing, backing_size - 0x400, 0x400);
        memory_region_add_subregion(&cpu->internal, 0xF200, &cpu->iram_mirror);
    }""")
    s=once(s,'    DEFINE_PROP_BOOL("power-down", C166CPU, has_power_down, true),','    DEFINE_PROP_BOOL("power-down", C166CPU, has_power_down, true),\n    DEFINE_PROP_BOOL("pmb7850-iram", C166CPU, pmb7850_iram, false),')
    c.write_text(s)
    s=soc.read_text()
    s=once(s,"    MemoryRegion code_iram;","    MemoryRegion code_iram;\n    MemoryRegion code_iram_mirror;")
    a="    memory_region_add_subregion_overlap(system, C166_CODE_SPACE_BASE + C166_IRAM_BASE, &soc->code_iram, 1);"
    s=once(s,a,a+"""
    if (soc->cpu->pmb7850_iram) {
        memory_region_init_alias(&soc->code_iram_mirror, OBJECT(soc), "c166-soc.code-iram-mirror",
            &soc->cpu->iram_mirror, 0, 0x400);
        memory_region_add_subregion_overlap(system, C166_CODE_SPACE_BASE + 0xF200,
            &soc->code_iram_mirror, 1);
    }""")
    s=once(s,"    soc->cpu = C166_CPU(cpu);","    soc->cpu = C166_CPU(cpu);\n    if (C166_SOC_GET_CLASS(soc)->chip == &pmb7850_chip) {\n        qdev_prop_set_bit(DEVICE(cpu), \"pmb7850-iram\", true);\n    }")
    soc.write_text(s)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
