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
