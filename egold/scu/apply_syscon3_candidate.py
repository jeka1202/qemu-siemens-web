#!/usr/bin/env python3
"""Opt-in PMB7850 F1D4 configuration-latch hypothesis.
Evidence: three C55 images dynamically access the same AND/OR masks 0x20,
0x1000, 0x2000 through ESFR EA, after the ordinary SCU control sequence.
Pinned upstream maps F1D4 as SCU_SYSCON3 for PMB7870/7880, not PMB7850.
The candidate only stores the observed bits, using the unchanged SCU
protection gate. Reset zero is a derivative hypothesis. No clocks, DSP
commands, guest data, or protection behavior are fabricated. With the
option off F1D4 keeps the original unmapped behavior.
"""
from pathlib import Path
import sys

def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Unexpected source anchor: "+a)
    return s.replace(a,b,1)

root=Path(sys.argv[1])
p=root/"hw/ifx16/scu/scu.c"
s=p.read_text()
s=once(s,'#include "hw/core/irq.h"','#include "hw/core/irq.h"\n#include "hw/core/qdev-properties.h"')
s=once(s,"    uint16_t syscon1;","    uint16_t syscon1;\n    uint16_t candidate_syscon3;\n    bool syscon3_candidate;")
s=once(s,"        case SCU_SYSCON1:\n            return p->syscon1;",
       "        case SCU_SYSCON1:\n            return p->syscon1;\n        case SCU_SYSCON3:\n            return p->syscon3_candidate ? p->candidate_syscon3 : 0;")
s=once(s,"        case SCU_RSTCON:\n            if (is_unlocked)",
       "        case SCU_SYSCON3:\n            if (p->syscon3_candidate && is_unlocked)\n                p->candidate_syscon3 = value & 0x3020;\n            break;\n        case SCU_RSTCON:\n            if (is_unlocked)")
s=once(s,"    p->syscon1 = 0;","    p->syscon1 = 0;\n    p->candidate_syscon3 = 0;")
s=once(s,"    .version_id = 1,\n    .minimum_version_id = 1,","    .version_id = 2,\n    .minimum_version_id = 1,")
s=once(s,"        VMSTATE_UINT16(rstcon, C166Scu),","        VMSTATE_UINT16(rstcon, C166Scu),\n        VMSTATE_UINT16_V(candidate_syscon3, C166Scu, 2),")
s=once(s,"static void scu_class_init(ObjectClass *oc, const void *_data) {",
       "static const Property scu_candidate_props[] = {\n    DEFINE_PROP_BOOL(\"egold-syscon3-candidate\", C166Scu, syscon3_candidate, false),\n};\n\nstatic void scu_class_init(ObjectClass *oc, const void *_data) {\n    device_class_set_props(DEVICE_CLASS(oc), scu_candidate_props);")
p.write_text(s)
p=root/"hw/ifx16/soc/chips.c"
s=p.read_text()
a="static const C166ChipMmio pmb7850_scu_mmio[] = {"
s=once(s,a,a+"\n    { 0x01D4,   0xF1D4 }, /* mapped only with opt-in candidate */")
p.write_text(s)
p=root/"hw/ifx16/soc/soc.c"
s=p.read_text()
a="            uint32_t address = module->mmio[j].addr;"
s=once(s,a,a+"""
            if (chip == &pmb7850_chip && address == 0xF1D4 &&
                !object_property_get_bool(OBJECT(dev), "egold-syscon3-candidate", &error_abort))
                continue;
""")
p.write_text(s)
