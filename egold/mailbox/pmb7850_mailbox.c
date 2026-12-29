/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental PMB7850 boot mailbox protocol, inferred from actual
 * C60 FW27 instructions and native QEMU trace 52213440542:
 * E806 startup commands 1/3/4/8/A/B, EF3A select bit 0, F1B2 pulse, EF3E busy bit 0
 * and E806 completion bit 15. This is NOT an OakDSP implementation.
 * Only these commands are acknowledged. Native 0.14 CC7 watchpoint
 * confirms 1/3/A/B raise the very same 4744 completion error. Other
 * commands are retained and logged, never falsely completed.
 * 20 us is an experimental reply latency below the firmware's
 * measured timer deadline, not a silicon measurement. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_MAILBOX "pmb7850-mailbox"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Mailbox, PMB7850_MAILBOX)
enum { MBOX_COMMAND=0, MBOX_SELECT=2, MBOX_BUSY=4, MBOX_PULSE=6 };
struct Pmb7850Mailbox {
    Ifx16Module parent_obj;
    uint16_t command, select, busy, pulse;
    int64_t ready_ns;
};
static const DebugReg mbox_reg[]={
    {"COMMAND",MBOX_COMMAND,NULL,0},{"SELECT",MBOX_SELECT,NULL,0},
    {"BUSY",MBOX_BUSY,NULL,0},{"PULSE",MBOX_PULSE,NULL,0},
};
static const DebugRegs mbox_regs={
    .regs=mbox_reg,.count=ARRAY_SIZE(mbox_reg),.reg_size=2,.addr_digits=4,
};
/* Separate model observation: includes debugger/device access, not a
 * physical device capture or proof of a CPU-side transaction. */
static void mbox_obs(Pmb7850Mailbox *s, const char *event, unsigned offset) {
    static unsigned count;
    if (g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") != 0) {
        return;
    }
    if (count < 16384) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-mbox-device ns=%" PRId64 " event=%s off=%u select=%u busy=%u done=%u pulse=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), event, offset,
            (unsigned)(s->select & 1), (unsigned)(s->busy & 1),
            (unsigned)((s->command >> 15) & 1), (unsigned)(s->pulse & 1));
    } else if (count == 16384) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-mbox-device truncated\n");
    }
}
static void mbox_update(Pmb7850Mailbox *s) {
    if(s->ready_ns && qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)>=s->ready_ns) {
        s->ready_ns=0;
        s->busy &=~1;
        s->command|=0x8000;
        DEBUG_LOG(&s->parent_obj.dbg,"startup mailbox completion %04x\n",s->command);
        mbox_obs(s,"complete",MBOX_COMMAND);
    }
}
static uint32_t mbox_read(Ifx16Module *module,uint32_t offset) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(module);
    mbox_update(s);
    mbox_obs(s,"read",offset);
    switch(offset) {
    case MBOX_COMMAND:return s->command;
    case MBOX_SELECT:return s->select;
    case MBOX_BUSY:return s->busy;
    case MBOX_PULSE:return s->pulse;
    default:return 0;
    }
}
static void mbox_write(Ifx16Module *module,uint32_t offset,uint32_t value) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(module);
    mbox_update(s);
    switch(offset) {
    case MBOX_COMMAND:
        s->command=value;
        s->ready_ns=0;
        s->busy &=~1;
        break;
    case MBOX_SELECT:s->select=value;break;
    case MBOX_BUSY:s->busy=(value & ~1)|(s->busy & 1);break;
    case MBOX_PULSE:
        /* Observation only: do not interpret additional DSP host signals. */
        if (s->pulse != value) {
            DEBUG_LOG(&s->parent_obj.dbg,
                "egold-mailbox-pulse old=%u new=%u select0=%u busy0=%u done=%u\n",
                s->pulse & 0xf, value & 0xf, s->select & 1,
                s->busy & 1, (s->command >> 15) & 1);
        }
        if(!(s->pulse&1) && (value&1) && (s->select&1)) {
            if(s->command==1 || s->command==3 || s->command==4 ||
               s->command==8 || s->command==0xa || s->command==0xb) {
                s->busy|=1;
                s->ready_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+20000;
                DEBUG_LOG(&s->parent_obj.dbg,"startup mailbox command %04x\n",s->command);
                mbox_obs(s,"accept",MBOX_COMMAND);
            } else if(s->command && !(s->command&0x8000)) {
                qemu_log_mask(LOG_UNIMP,"pmb7850-mailbox: unimplemented DSP command %04x\n",s->command);
                mbox_obs(s,"unsupported",MBOX_COMMAND);
            }
        }
        s->pulse=value;
        break;
    }
    mbox_obs(s,"write",offset);
}
static void mbox_reset(Object *obj,ResetType type) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(obj);
    s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;
}
static void mbox_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&mbox_regs;mc->read=mbox_read;mc->write=mbox_write;
    RESETTABLE_CLASS(oc)->phases.hold=mbox_reset;
}
static const TypeInfo mbox_type={
    .name=TYPE_PMB7850_MAILBOX,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Mailbox),.class_init=mbox_class_init,
};
static void mbox_register_types(void){type_register_static(&mbox_type);}
type_init(mbox_register_types)
