#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Map the measured physical C60 PMB7850 synchronization/reset interface.

Only the explicit hash-verified ROM mode uses this behavior. The default
mailbox and synthetic bridge remain unchanged. Sources: hwdb a928063a5,
egold-dev f9381964. No claim of matching original C55 hardware version.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,patches):
    p=root/path;s=p.read_text()
    for a,b in patches:
        assert s.count(a)==1,(path,a,s.count(a))
        s=s.replace(a,b,1)
    p.write_text(s)
edit("hw/ifx16/soc/chips.c",[
    ("static const C166ChipMmio pmb7850_mailbox_mmio[] = {",
     "static const int pmb7850_mailbox_irqs[] = { 23, 40, 41 };\nstatic const C166ChipMmio pmb7850_mailbox_mmio[] = {"),
    ("    { 0x04, 0xEF3E }, { 0x06, 0xF1B2 },",
     "    { 0x04, 0xEF3E }, { 0x06, 0xF1B2 },\n    { 0x08, 0xEF3C }, { 0x0A, 0xEFE0 },\n    { 0x0C, 0xEFD4 }, { 0x0E, 0xEFD8 },\n    { 0x10, 0xEF32 }, { 0x12, 0xEF34 },\n    { 0x14, 0xEF36 }, { 0x16, 0xEF38 },"),
    ("pmb7850_mailbox_mmio, ARRAY_SIZE(pmb7850_mailbox_mmio), NULL, 0",
     "pmb7850_mailbox_mmio, ARRAY_SIZE(pmb7850_mailbox_mmio), pmb7850_mailbox_irqs, ARRAY_SIZE(pmb7850_mailbox_irqs)")
])
edit("hw/ifx16/soc/soc.c",[
    ("        const C166ChipConstant *constant = &chip->constants[i];\n        uint32_t address = constant->address;",
     """        const C166ChipConstant *constant = &chip->constants[i];
        /* In measured mode allow the actual DSP to write the startup word
         * into the same shared backing memory. Keep legacy behavior otherwise. */
        if (constant->address == 0xe800 && has_module(soc, "MAILBOX") &&
            object_property_get_bool(OBJECT(soc_get_module(soc, "MAILBOX")),
                                     "egold-oak-mask-rom", &error_abort)) {
            continue;
        }
        uint32_t address = constant->address;""")
])
edit("hw/ifx16/mailbox/pmb7850_mailbox.c",[
    ('#include "hw/core/qdev-properties.h"','#include "hw/core/qdev-properties.h"\n#include "hw/core/irq.h"'),
    ("enum { MBOX_COMMAND=0, MBOX_SELECT=2, MBOX_BUSY=4, MBOX_PULSE=6 };",
     "enum { MBOX_COMMAND=0, MBOX_SELECT=2, MBOX_BUSY=4, MBOX_PULSE=6,\n       MBOX_CFRESET=8, MBOX_DSP_CTRL=10, MBOX_CLK_REQ=12, MBOX_CLK_STAT=14,\n       MBOX_SEMS=16, MBOX_SEMR=18, MBOX_SEM=20, MBOX_CFID=22 };"),
    ("    Pmb7850OakBridge oak;","    Pmb7850OakBridge oak;\n    qemu_irq dsp_irq[3];"),
    ('    {"BUSY",MBOX_BUSY,NULL,0},{"PULSE",MBOX_PULSE,NULL,0},',
     '''    {"BUSY",MBOX_BUSY,NULL,0},{"PULSE",MBOX_PULSE,NULL,0},
    {"CFRESET",MBOX_CFRESET,NULL,0},{"DSP_CTRL",MBOX_DSP_CTRL,NULL,0},
    {"CLK_REQ",MBOX_CLK_REQ,NULL,0},{"CLK_STAT",MBOX_CLK_STAT,NULL,0},
    {"SEMS",MBOX_SEMS,NULL,0},{"SEMR",MBOX_SEMR,NULL,0},
    {"SEM",MBOX_SEM,NULL,0},{"CFID",MBOX_CFID,NULL,0},'''),
    ("    mbox_obs(s,\"read\",offset);\n    switch(offset) {",
     '''    if (s->oak.real) {
        switch(offset) {
        case MBOX_COMMAND:return pmb7850_oak_shared_read(&s->oak,3);
        case MBOX_BUSY:return s->oak.real->flags;
        case MBOX_PULSE:return s->pulse;
        case MBOX_DSP_CTRL:return s->oak.control;
        case MBOX_CLK_REQ:case MBOX_CLK_STAT:return s->oak.clock_req;
        case MBOX_SEM:return pmb7850_dsp_sem_status(s->oak.real,0);
        case MBOX_CFID:return 0xaa01;
        default:return 0;
        }
    }
    mbox_obs(s,"read",offset);
    switch(offset) {'''),
    ("    mbox_update(s);\n    switch(offset) {\n    case MBOX_COMMAND:",
     '''    mbox_update(s);
    if (s->oak.real) {
        switch(offset) {
        case MBOX_COMMAND:pmb7850_oak_shared_write(&s->oak,3,value);break;
        case MBOX_SELECT:pmb7850_dsp_mcu_set_flags(s->oak.real,value);break;
        case MBOX_CFRESET:pmb7850_dsp_mcu_clear_flags(s->oak.real,value);break;
        case MBOX_PULSE: {
            uint16_t rising=value&~s->pulse;
            s->pulse=value;
            pmb7850_oak_pulse(&s->oak,rising);
            break;
        }
        case MBOX_DSP_CTRL:pmb7850_oak_control_write(&s->oak,value);break;
        case MBOX_CLK_REQ:s->oak.clock_req=value&7;pmb7850_oak_run(&s->oak);break;
        case MBOX_SEMS:pmb7850_dsp_sem_request(s->oak.real,0,value);break;
        case MBOX_SEMR:pmb7850_dsp_sem_release(s->oak.real,0,value);break;
        default:break;
        }
        return;
    }
    switch(offset) {
    case MBOX_COMMAND:'''),
    ("    pmb7850_oak_reset(&s->oak);","    pmb7850_oak_reset(&s->oak);\n    if (s->oak.real) pmb7850_oak_run(&s->oak);"),
    ("static void mbox_realize(DeviceState *dev, Error **errp) {\n    pmb7850_oak_realize(&PMB7850_MAILBOX(dev)->oak, errp);\n}",
     '''static void mbox_host_irq(void *opaque,unsigned n) {
    Pmb7850Mailbox *s=opaque;
    if(n<3)qemu_irq_pulse(s->dsp_irq[n]);
}
static void mbox_instance_init(Object *obj) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(obj);
    qdev_init_gpio_out_named(DEVICE(obj),s->dsp_irq,"irq",3);
}
static void mbox_realize(DeviceState *dev, Error **errp) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(dev);
    if(!pmb7850_oak_realize(&s->oak,errp))return;
    if(s->oak.real) {
        s->oak.real->host_irq=mbox_host_irq;
        s->oak.real->host_irq_opaque=s;
    }
}'''),
    ('    DEFINE_PROP_STRING("egold-oak-program", Pmb7850Mailbox, oak.program_path),',
     '    DEFINE_PROP_BOOL("egold-oak-mask-rom", Pmb7850Mailbox, oak.mask_rom, false),\n    DEFINE_PROP_STRING("egold-oak-program", Pmb7850Mailbox, oak.program_path),'),
    (".instance_size=sizeof(Pmb7850Mailbox),.class_init=mbox_class_init,",
     ".instance_size=sizeof(Pmb7850Mailbox),.instance_init=mbox_instance_init,.class_init=mbox_class_init,")
])
