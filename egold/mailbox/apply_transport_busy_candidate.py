#!/usr/bin/env python3
"""Opt-in mailbox transport timing experiment, not an OAK78 command implementation.
Actual C55 code pulses F1B2 1->0 and waits for EF3E bit 0 to clear.
The existing model returns idle immediately on unimplemented command words.
Candidate asserts only a bounded transport BUSY phase using the existing
20-us experimental latency, then clears BUSY without setting completion,
altering command, or synthesizing any DSP payload. Default behavior intact.
Separate event-only observations record transaction events and bits, not
command words/data, independent of raw MMIO tracing.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/mailbox/pmb7850_mailbox.c"
s=p.read_text()
def once(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b,1)
once('#include "hw/ifx16/mod.h"','#include "hw/ifx16/mod.h"\n#include "hw/core/qdev-properties.h"')
once('    int64_t ready_ns;','    int64_t ready_ns;\n    bool transport_busy_candidate;\n    bool pending_transport_only;')
once('if (g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") != 0) {','if (g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") != 0 &&\n        g_strcmp0(g_getenv("EGOLD_MBOX_EVENT_ONLY"), "1") != 0) {')
once('        s->command|=0x8000;','''        if (s->pending_transport_only) {
            s->pending_transport_only = false;
            mbox_obs(s,"transport-idle",MBOX_BUSY);
            return;
        }
        s->command|=0x8000;''')
once('        s->command=value;\n        s->ready_ns=0;',
     '        s->command=value;\n        s->pending_transport_only=false;\n        s->ready_ns=0;')
once('                s->busy|=1;\n                s->ready_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+20000;',
     '                s->busy|=1;\n                s->pending_transport_only=false;\n                s->ready_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+20000;')
once('                mbox_obs(s,"unsupported",MBOX_COMMAND);',
     '''                mbox_obs(s,"unsupported",MBOX_COMMAND);
                if (s->transport_busy_candidate && !s->ready_ns) {
                    s->busy |= 1;
                    s->pending_transport_only = true;
                    s->ready_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) + 20000;
                    mbox_obs(s,"transport-busy",MBOX_BUSY);
                }''')
once('s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;',
     's->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;s->pending_transport_only=false;')
once('static void mbox_class_init(ObjectClass *oc,const void *unused) {',
     '''static const Property mbox_candidate_props[] = {
    DEFINE_PROP_BOOL("egold-transport-busy-candidate", Pmb7850Mailbox, transport_busy_candidate, false),
};
static void mbox_class_init(ObjectClass *oc,const void *unused) {
    device_class_set_props(DEVICE_CLASS(oc), mbox_candidate_props);''')
p.write_text(s)
