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
s=s.replace(a,a+"\n    { 0x40, 0xE040 }, { 0x42, 0xE042 }, { 0x80, 0xE080 }, { 0x400, 0xE400 },",1)
p.write_text(s)

# Mailbox bridge is installed by apply_measured_oak.py first.
p=root/"hw/ifx16/mailbox/pmb7850_mailbox.c"
s=p.read_text()
a="static void mbox_host_irq(void *opaque,unsigned n) {"
assert s.count(a)==1
s=s.replace(a,"""void pmb7850_mailbox_tpu_event(Object *obj,unsigned code,bool receiver) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(obj);
    pmb7850_oak_tpu_event(&s->oak,code,receiver);
}
"""+a,1)
p.write_text(s)
p=root/"hw/ifx16/soc/soc.c"
s=p.read_text()
a="    if (!soc_realize_modules(soc, errp) || !soc_resolve_nets(soc, errp))\n        return;"
assert s.count(a)==1
s=s.replace(a,a+"""
    if (has_module(soc, "TPU") && has_module(soc, "MAILBOX"))
        pmb7850_tpu_set_mailbox(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"MAILBOX")));""",1)
p.write_text(s)

# The PMB7850 register map documents SCU EXI6 source B as TPU INT_GP2.
# Class 11 -> GP2 is an opt-in behavior hypothesis, not a measured decoder map.
# Keep the ordinary SCU edge selection and ITC masking in the delivery path.
p=root/"hw/ifx16/soc/chips.c"
s=p.read_text()
a="static const C166ChipWire pmb7850_wires[] = {"
assert s.count(a)==1
s=s.replace(a,a+'\n    { "TPU", "GP2", 0, "SCU", "EXB", 6 },',1)
p.write_text(s)
p=root/"hw/ifx16/mailbox/pmb7850_oak_bridge.h"
s=p.read_text()
a="void pmb7850_tpu_set_mailbox(Object *,Object *);"
assert s.count(a)==1
s=s.replace(a,a+"\nvoid pmb7850_tpu_set_scu(Object *,Object *);",1)
p.write_text(s)
p=root/"hw/ifx16/soc/soc.c"
s=p.read_text()
a='        pmb7850_tpu_set_mailbox(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"MAILBOX")));'
assert s.count(a)==1
s=s.replace(a,a+'''
    if (has_module(soc,"TPU") && has_module(soc,"SCU"))
        pmb7850_tpu_set_scu(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"SCU")));''',1)
p.write_text(s)
p=root/"hw/ifx16/scu/scu.c"
s=p.read_text()
a="static bool scu_get_source(const C166Scu *p, int n) {"
b=r'''unsigned c166_scu_gp2_route(Object *obj);
unsigned c166_scu_gp2_route(Object *obj) {
    const C166Scu *p=C166_SCU(obj);
    unsigned select=extract32(p->exisel,12,2);
    unsigned edges=extract32(p->exicon,12,2);
    if(!edges||!select)return 0;
    return select==1?1:2;
}
'''+a
assert s.count(a)==1
p.write_text(s.replace(a,b,1))

# Public ITC node 65 interrupt enable, not a guest flag override.
p=root/"hw/ifx16/mailbox/pmb7850_oak_bridge.h"
s=p.read_text()
a="void pmb7850_tpu_set_scu(Object *,Object *);"
assert s.count(a)==1
p.write_text(s.replace(a,a+"\nvoid pmb7850_tpu_set_itc(Object *,Object *);",1))
p=root/"hw/ifx16/soc/soc.c"
s=p.read_text()
a='        pmb7850_tpu_set_scu(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"SCU")));'
assert s.count(a)==1
p.write_text(s.replace(a,a+'''
    if (has_module(soc,"TPU") && has_module(soc,"ITC"))
        pmb7850_tpu_set_itc(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"ITC")));''',1))
p=root/"hw/ifx16/itc/itc.c"
s=p.read_text()
a="static bool is_node_requesting(uint32_t ic) {"
b=r'''bool c166_itc_tpu_compare1_enabled(Object *obj);
bool c166_itc_tpu_compare1_enabled(Object *obj) {
    C166Itc *p=C166_ITC(obj);
    return (p->ic[65]&ITC_IC_IE)!=0;
}
'''+a
assert s.count(a)==1
p.write_text(s.replace(a,b,1))
