#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Install opt-in native Oak execution bridge in the pinned experimental QEMU.

No device integration unless a caller explicitly supplies a DSP image and map
parameter. The pulse-driven scheduling is a provisional test harness, not
verified silicon wiring. Existing default mailbox is kept unchanged.
"""
from pathlib import Path
import subprocess,sys,shutil
root=Path(sys.argv[1]);here=Path(__file__).resolve().parent
dst=root/"hw/ifx16/mailbox"
assert dst.is_dir()
for name in ("oak_native.h","oak_native_decode.c","oak_native.c","pmb7850_oak_bridge.h","pmb7850_oak_bridge.c","pmb7850_dsp.h","pmb7850_dsp.c"):
    shutil.copyfile(here/name,dst/name)
subprocess.run([sys.executable,str(here/"gen_native_decode.py"),str(dst)],check=True)
def edit(path,patches):
    p=root/path;s=p.read_text()
    for a,b in patches:
        assert s.count(a)==1,(path,a,s.count(a))
        s=s.replace(a,b,1)
    p.write_text(s)
edit("hw/ifx16/meson.build",[
    ("  'mailbox/pmb7850_mailbox.c',","  'mailbox/pmb7850_mailbox.c',\n  'mailbox/oak_native.c', 'mailbox/oak_native_decode.c', 'mailbox/pmb7850_oak_bridge.c', 'mailbox/pmb7850_dsp.c',")
])
edit("hw/ifx16/soc/soc.c",[
    ('#include "hw/ifx16/mod.h"','#include "hw/ifx16/mod.h"\n#include "../mailbox/pmb7850_oak_bridge.h"'),
    ('    object_property_set_link(OBJECT(soc->cpu), "xbus-ram", OBJECT(&soc->xbus_ram), &error_abort);',
     '    object_property_set_link(OBJECT(soc->cpu), "xbus-ram", OBJECT(&soc->xbus_ram), &error_abort);\n    if (has_module(soc, "MAILBOX"))\n        pmb7850_mailbox_set_shared(OBJECT(soc_get_module(soc, "MAILBOX")), &soc->xbus_ram);')
])
edit("hw/ifx16/mailbox/pmb7850_mailbox.c",[
    ('#include "hw/ifx16/mod.h"','#include "hw/ifx16/mod.h"\n#include "hw/core/qdev-properties.h"\n#include "pmb7850_oak_bridge.h"'),
    ('    int64_t ready_ns;','    int64_t ready_ns;\n    Pmb7850OakBridge oak;'),
    ('static void mbox_update(Pmb7850Mailbox *s) {','static void mbox_update(Pmb7850Mailbox *s) {\n    if (s->oak.enabled) return;'),
    ('    case MBOX_COMMAND:return s->command;','    case MBOX_COMMAND:return s->oak.enabled ? pmb7850_oak_shared_read(&s->oak, 3) : s->command;'),
    ('    case MBOX_COMMAND:\n        s->command=value;','    case MBOX_COMMAND:\n        if (s->oak.enabled) { pmb7850_oak_shared_write(&s->oak, 3, value); break; }\n        s->command=value;'),
    ('            if(s->command==1 || s->command==3 || s->command==4 ||','            if (s->oak.enabled) {\n                pmb7850_oak_run(&s->oak);\n            } else if(s->command==1 || s->command==3 || s->command==4 ||'),
    ('    s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;','    s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;\n    pmb7850_oak_reset(&s->oak);'),
    ('static void mbox_class_init(ObjectClass *oc,const void *unused) {', '''void pmb7850_mailbox_set_shared(Object *obj, MemoryRegion *mr) {
    PMB7850_MAILBOX(obj)->oak.shared = mr;
}
static void mbox_realize(DeviceState *dev, Error **errp) {
    pmb7850_oak_realize(&PMB7850_MAILBOX(dev)->oak, errp);
}
static const Property mbox_oak_props[] = {
    DEFINE_PROP_STRING("egold-oak-program", Pmb7850Mailbox, oak.program_path),
    DEFINE_PROP_STRING("egold-oak-data", Pmb7850Mailbox, oak.data_path),
    DEFINE_PROP_UINT32("egold-oak-program-base", Pmb7850Mailbox, oak.program_base, 0),
    DEFINE_PROP_UINT32("egold-oak-data-base", Pmb7850Mailbox, oak.data_base, 0),
    DEFINE_PROP_UINT32("egold-oak-shared-base", Pmb7850Mailbox, oak.shared_base, 0x10000),
    DEFINE_PROP_UINT32("egold-oak-entry", Pmb7850Mailbox, oak.entry, 0),
    DEFINE_PROP_UINT32("egold-oak-step-limit", Pmb7850Mailbox, oak.step_limit, 1000),
};
static void mbox_class_init(ObjectClass *oc,const void *unused) {
    DeviceClass *dc=DEVICE_CLASS(oc);
    dc->realize=mbox_realize;
    device_class_set_props(dc,mbox_oak_props);''')
])
