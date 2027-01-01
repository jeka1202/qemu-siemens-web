#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify access to documented PMB7850 MCU_DSP_INT_ACK fields.

hwdb maps register F1B2: [3:0] MCU request, [7:4] MCU ACK,
[11:8] DSP ACK. Exact ACK semantics remain unknown. This does NOT
change the register, generate replies or reveal values.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/mailbox/pmb7850_mailbox.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit("static uint32_t mbox_read(Ifx16Module *module,uint32_t offset) {",r'''
static void mbox_ack_observe(unsigned kind)
{
    static uint32_t count[5];
    if(g_strcmp0(g_getenv("EGOLD_OAK_ACK_OBSERVE"),"1")!=0)return;
    if(kind>=ARRAY_SIZE(count))return;
    uint32_t n=count[kind];if(n<UINT32_MAX)n=++count[kind];
    if(n&&(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-oak-ack ns=%" PRId64 " kind=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),kind,n);
}
static uint32_t mbox_read(Ifx16Module *module,uint32_t offset) {''')
edit("    if (s->oak.real) {\n        switch(offset) {\n        case MBOX_COMMAND:return pmb7850_oak_shared_read(&s->oak,3);",
"""    if (s->oak.real) {
        if(offset==MBOX_PULSE)mbox_ack_observe(0);
        switch(offset) {
        case MBOX_COMMAND:return pmb7850_oak_shared_read(&s->oak,3);""")
edit("        case MBOX_PULSE: {\n            uint16_t rising=value&~s->pulse;",
"""        case MBOX_PULSE: {
            if(value&0x000f)mbox_ack_observe(1);
            if(value&0x00f0)mbox_ack_observe(2);
            if(value&0x0f00)mbox_ack_observe(3);
            if(!(value&0x0fff))mbox_ack_observe(4);
            uint16_t rising=value&~s->pulse;""")
p.write_text(s)
