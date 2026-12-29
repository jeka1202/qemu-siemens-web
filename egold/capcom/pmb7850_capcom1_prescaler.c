/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PMB7850 CAPCOM1 internal timers.
 * C166 user manual section 8.1, CAPCOM T0/T1 registers and reload:
 * FE50 T0, FE52 T1, FE54 T0REL, FE56 T1REL, FF50 T01CON.
 * Timer mode prescaler fCPU / 2^(TxI+3), rising overflow reload and
 * IRQ32/33 (PMB7850 hwdb ITC IC32 FF9C / IC33 FF9E).
 * Native C60 trace 52218573627 stalls at 861DCA polling FF9C.7.
 * CC7 retains previous data register; compare/capture and external
 * counter mode remain unimplemented. No synthetic IRQ injection. */
#include "qemu/osdep.h"
#include "hw/core/irq.h"
#include "hw/core/qdev-clock.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_CAPCOM1 "pmb7850-capcom1"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Capcom1, PMB7850_CAPCOM1)
enum { CC7=0, T0=2, T1=4, T0REL=6, T1REL=8, T01CON=10, CCM0=12, CCM1=14 };
typedef struct CapTimer { Ifx16Counter counter; Pmb7850Capcom1 *parent; uint16_t reload; unsigned index; } CapTimer;
struct Pmb7850Capcom1 {
    Ifx16Module parent_obj;
    Clock *clock;
    Ifx16Prescaler prescaler;
    qemu_irq irq[2];
    CapTimer timer[2];
    uint16_t cc7,con,ccm[2];
};
static const DebugReg reg[]={{"CC7",CC7,NULL,0},{"T0",T0,NULL,0},{"T1",T1,NULL,0},{"T0REL",T0REL,NULL,0},{"T1REL",T1REL,NULL,0},{"T01CON",T01CON,NULL,0},{"CCM0",CCM0,NULL,0},{"CCM1",CCM1,NULL,0}};
static const DebugRegs regs={.regs=reg,.count=ARRAY_SIZE(reg),.reg_size=2,.addr_digits=4};
/* A hardware timer reloads at every overflow even if the virtual machine
 * is sampled at an overdue QEMU callback boundary. Advance to the exact
 * latest reload boundary, preserving sub-tick phase and latching the real
 * interrupt once. This avoids a transient count below TxREL. */
/* Use the shared continuously running upstream prescaler. A counter's
 * overflow boundary is represented in pulses, not nanoseconds. */
static uint64_t cap_current_pulse(const Ifx16Counter *c) {
    const Ifx16Prescaler *p=c->prescaler;
    int64_t elapsed=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)-p->start;
    return (p->start_cycles+clock_ns_to_ticks(p->clock,elapsed))/c->divider;
}
static uint64_t cap_reload_period(const CapTimer *t) {
    return (uint64_t)0x10000-t->reload;
}
static void cap_sync(CapTimer *t) {
    Ifx16Counter *c=&t->counter;
    if(!c->is_running||!clock_is_enabled(c->prescaler->clock))return;
    uint64_t now=cap_current_pulse(c);
    uint64_t first=c->start_pulse+((uint64_t)0x10000-c->count);
    if(now<first)return;
    uint64_t period=cap_reload_period(t);
    c->start_pulse=first+((now-first)/period)*period;
    ifx16_counter_reload(c,t->reload);
    qemu_irq_pulse(t->parent->irq[t->index]);
}
static void cap_update(Pmb7850Capcom1 *s) {
    for(unsigned i=0;i<2;i++) {
        cap_sync(&s->timer[i]);
        uint8_t ctrl=s->con>>(i*8);
        ifx16_counter_configure(&s->timer[i].counter,8u<<(ctrl&7),!!(ctrl&0x40)&&!(ctrl&8),false);
    }
}
static void cap_overflow(void *opaque) {
    CapTimer *t=opaque;
    Ifx16Counter *c=&t->counter;
    /* Generic counter_tick has advanced to the first overflow pulse. */
    if(clock_is_enabled(c->prescaler->clock)) {
        uint64_t now=cap_current_pulse(c);
        if(now>c->start_pulse) {
            uint64_t period=cap_reload_period(t);
            c->start_pulse+=((now-c->start_pulse)/period)*period;
        }
    }
    ifx16_counter_reload(c,t->reload);
    qemu_irq_pulse(t->parent->irq[t->index]);
}
static uint32_t cap_read(Ifx16Module *m,uint32_t offset) {
    Pmb7850Capcom1 *s=PMB7850_CAPCOM1(m);
    switch(offset) {
    case CC7:return s->cc7;
    case T0:case T1: {
        CapTimer *t=&s->timer[(offset-T0)/2];
        cap_sync(t);
        return ifx16_counter_get(&t->counter);
    }
    case T0REL:case T1REL:return s->timer[(offset-T0REL)/2].reload;
    case T01CON:return s->con;
    case CCM0:case CCM1:return s->ccm[(offset-CCM0)/2];
    default:return 0;
    }
}
static void cap_write(Ifx16Module *m,uint32_t offset,uint32_t value) {
    Pmb7850Capcom1 *s=PMB7850_CAPCOM1(m);
    switch(offset) {
    case CC7:s->cc7=value;break;
    case T0:case T1: {
        CapTimer *t=&s->timer[(offset-T0)/2];cap_sync(t);
        ifx16_counter_set(&t->counter,value);break;
    }
    case T0REL:case T1REL: {
        CapTimer *t=&s->timer[(offset-T0REL)/2];cap_sync(t);
        t->reload=value;break;
    }
    case T01CON:s->con=value&0x4f4f;cap_update(s);break;
    case CCM0:case CCM1:s->ccm[(offset-CCM0)/2]=value;break;
    }
}
static void cap_clock(void *opaque,ClockEvent e) {
    Pmb7850Capcom1 *s=opaque;
    if(e==ClockPreUpdate) {
        for(unsigned i=0;i<2;i++)cap_sync(&s->timer[i]);
        ifx16_prescaler_rebase(&s->prescaler);
        return;
    }
    for(unsigned i=0;i<2;i++)ifx16_counter_schedule(&s->timer[i].counter);
}
static void cap_init(Object *obj) {
    Pmb7850Capcom1 *s=PMB7850_CAPCOM1(obj);
    s->clock=qdev_init_clock_in(DEVICE(obj),"clk",cap_clock,s,ClockPreUpdate|ClockUpdate);
    s->prescaler.clock=s->clock;
    for(unsigned i=0;i<2;i++){
        s->timer[i].parent=s;s->timer[i].index=i;
        ifx16_counter_init(&s->timer[i].counter,&s->prescaler,cap_overflow,&s->timer[i]);
    }
    qdev_init_gpio_out_named(DEVICE(obj),s->irq,"irq",2);
}
static void cap_reset(Object *obj,ResetType type) {
    Pmb7850Capcom1 *s=PMB7850_CAPCOM1(obj);
    s->cc7=s->con=s->ccm[0]=s->ccm[1]=0;
    /* Stop counters before rebasing to cycle zero; restore reset values afterwards. */
    for(unsigned i=0;i<2;i++)ifx16_counter_configure(&s->timer[i].counter,8,false,false);
    ifx16_prescaler_reset(&s->prescaler);
    for(unsigned i=0;i<2;i++) {
        Ifx16Counter *c=&s->timer[i].counter;
        ifx16_counter_configure(c,8,false,false);
        s->timer[i].reload=0;ifx16_counter_set(c,0);
    }
}
static void cap_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->read=cap_read;mc->write=cap_write;
    RESETTABLE_CLASS(oc)->phases.hold=cap_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_CAPCOM1,.parent=TYPE_IFX16_MODULE,.instance_size=sizeof(Pmb7850Capcom1),.instance_init=cap_init,.class_init=cap_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
