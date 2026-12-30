#!/usr/bin/env python3
"""Experimental per-CS external-bus extension latch for observed PMB7850 ports.
C55 code sets FFD8 before BUSCON0, FFDA before BUSCON1, then clears them
when restoring bus config; confirmed static paired pattern on A55/C60/MC60.
The extension register semantics and timings are not known: retain writes
to the two independent configuration latches only. Readback and reset
zero are hypotheses, gated by a property. No altered memory mapping,
waitstates, flash data, or identification. Default off leaves unmapped.
"""
from pathlib import Path
import sys

def once(s,a,b):
    assert s.count(a)==1,a
    return s.replace(a,b,1)

root=Path(sys.argv[1])
p=root/"hw/ifx16/ebu/ebu.c";s=p.read_text()
s=once(s,'#include "hw/core/irq.h"','#include "hw/core/irq.h"\n#include "hw/core/qdev-properties.h"')
s=once(s,"    EbuWindow windows[EBU_WINDOW_COUNT];",
       "    EbuWindow windows[EBU_WINDOW_COUNT];\n    uint16_t candidate_extension[2];\n    bool extension_candidate;")
s=once(s,"static uint32_t ebu_read(Ifx16Module *module, uint32_t offset) {\n    return *find_register(C166_EBU(module), offset);",
       """#define EBU_CANDIDATE_EXT0 0x1c0
#define EBU_CANDIDATE_EXT1 0x1c2

static uint32_t ebu_read(Ifx16Module *module, uint32_t offset) {
    C166Ebu *p = C166_EBU(module);
    if (offset == EBU_CANDIDATE_EXT0 || offset == EBU_CANDIDATE_EXT1)
        return p->extension_candidate ? p->candidate_extension[(offset - EBU_CANDIDATE_EXT0) / 2] : 0;
    return *find_register(p, offset);""")
s=once(s,"    *find_register(p, offset) = value;",
       """    if (offset == EBU_CANDIDATE_EXT0 || offset == EBU_CANDIDATE_EXT1) {
        if (p->extension_candidate)
            p->candidate_extension[(offset - EBU_CANDIDATE_EXT0) / 2] = value;
        return;
    }
    *find_register(p, offset) = value;""")
s=once(s,"    qemu_irq_raise(p->rd_line);","    memset(p->candidate_extension, 0, sizeof(p->candidate_extension));\n    qemu_irq_raise(p->rd_line);")
s=once(s,"    .name = TYPE_C166_EBU,\n    .version_id = 1,","    .name = TYPE_C166_EBU,\n    .version_id = 2,")
s=once(s,"        VMSTATE_STRUCT_ARRAY(windows, C166Ebu, EBU_WINDOW_COUNT, 1, vmstate_ebu_window, EbuWindow),",
       "        VMSTATE_STRUCT_ARRAY(windows, C166Ebu, EBU_WINDOW_COUNT, 1, vmstate_ebu_window, EbuWindow),\n        VMSTATE_UINT16_ARRAY_V(candidate_extension, C166Ebu, 2, 2),")
s=once(s,"static void ebu_class_init(ObjectClass *oc, const void *_data) {",
       "static const Property ebu_candidate_props[] = {\n    DEFINE_PROP_BOOL(\"egold-bus-extension-candidate\", C166Ebu, extension_candidate, false),\n};\n\nstatic void ebu_class_init(ObjectClass *oc, const void *_data) {\n    device_class_set_props(DEVICE_CLASS(oc), ebu_candidate_props);")
p.write_text(s)
p=root/"hw/ifx16/ebu/regs.c";s=p.read_text()
a="static const DebugReg ebu_regs[] = {"
s=once(s,a,a+"\n    {\"CANDIDATE_EXT0\", 0x01C0, NULL, 0},\n    {\"CANDIDATE_EXT1\", 0x01C2, NULL, 0},")
p.write_text(s)
p=root/"hw/ifx16/soc/chips.c";s=p.read_text()
a="static const C166ChipMmio pmb7850_ebu_mmio[] = {"
s=once(s,a,a+"\n    { 0x01C0,   0xFFD8 },\n    { 0x01C2,   0xFFDA },")
p.write_text(s)
p=root/"hw/ifx16/soc/soc.c";s=p.read_text()
a="            uint32_t address = module->mmio[j].addr;"
s=once(s,a,a+"""
            if (chip == &pmb7850_chip && (address == 0xFFD8 || address == 0xFFDA) &&
                !object_property_get_bool(OBJECT(dev), "egold-bus-extension-candidate", &error_abort))
                continue;
""")
p.write_text(s)
