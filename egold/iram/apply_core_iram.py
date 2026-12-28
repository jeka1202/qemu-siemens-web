#!/usr/bin/env python3
"""PMB7850 3 KiB core IRAM extension. Physical C60 RAM map test confirms F200.
Keep generic C166 core's existing 2 KiB IRAM and detached-bank behavior unchanged.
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
    s=once(s,"struct C166CPUClass {","static inline unsigned c166_iram_base(const C166CPU *cpu) {\n    return cpu->pmb7850_iram ? 0xF200 : C166_IRAM_BASE;\n}\n\nstruct C166CPUClass {")
    h.write_text(s)
    s=c.read_text()
    s=once(s,"#define IRAM_BACKING_BASE 0xF400","#define IRAM_BACKING_BASE 0xF400\n\nstatic unsigned c166_iram_backing_base(const C166CPU *cpu) {\n    return cpu->pmb7850_iram ? 0xF200 : IRAM_BACKING_BASE;\n}")
    s=once(s,"env->cp >= C166_IRAM_BASE","env->cp >= c166_iram_base(cpu)")
    s=once(s,"env->cp - IRAM_BACKING_BASE","env->cp - c166_iram_backing_base(cpu)")
    s=once(s,"    uint32_t backing_size = C166_IRAM_END - IRAM_BACKING_BASE;\n    uint32_t iram_offset = C166_IRAM_BASE - IRAM_BACKING_BASE;\n    uint32_t iram_size = C166_IRAM_END - C166_IRAM_BASE;","    uint32_t base = c166_iram_base(cpu);\n    uint32_t backing_base = c166_iram_backing_base(cpu);\n    uint32_t backing_size = C166_IRAM_END - backing_base;\n    uint32_t iram_offset = base - backing_base;\n    uint32_t iram_size = C166_IRAM_END - base;")
    s=once(s,"&cpu->internal, C166_IRAM_BASE, &cpu->iram","&cpu->internal, base, &cpu->iram")
    s=once(s,'    DEFINE_PROP_BOOL("power-down", C166CPU, has_power_down, true),','    DEFINE_PROP_BOOL("power-down", C166CPU, has_power_down, true),\n    DEFINE_PROP_BOOL("pmb7850-iram", C166CPU, pmb7850_iram, false),')
    c.write_text(s)
    s=soc.read_text()
    s=once(s,"C166_CODE_SPACE_BASE + C166_IRAM_BASE, &soc->code_iram","C166_CODE_SPACE_BASE + c166_iram_base(soc->cpu), &soc->code_iram")
    s=once(s,"    soc->cpu = C166_CPU(cpu);","    soc->cpu = C166_CPU(cpu);\n    if (C166_SOC_GET_CLASS(soc)->chip == &pmb7850_chip) {\n        qdev_prop_set_bit(DEVICE(cpu), \"pmb7850-iram\", true);\n    }")
    soc.write_text(s)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
