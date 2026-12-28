/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental PMB7850 RTC model. Register names/addresses and 48-bit
 * timer chain follow Infineon C165UTAH RTC chapter 13 and original C60
 * FW27 RTC driver at 852462..85262A. PMB7850 synchronization control
 * CLC.4 inferred from firmware: set -> CON.ACCPOS, clear -> no access.
 * C60 service manual specifies 32.768 kHz. No unproven IRQ routing. */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"
#include "qemu/timer.h"
#include "qemu/host-utils.h"
#define TYPE_PMB7850_RTC "pmb7850-rtc"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Rtc, PMB7850_RTC)

enum { RTC_CLC, RTC_RELL=2, RTC_RELH=4, RTC_T14REL=6,
       RTC_T14=8, RTC_L=10, RTC_H=12, RTC_ISNC=14, RTC_CON=16,
       RTC_GATE=18 };
struct Pmb7850Rtc {
    Ifx16Module parent_obj;
    int64_t last;
    uint64_t fraction;
    uint16_t clc, con, isnc;
    uint16_t t14, t14rel, rell, relh, low, high, gate;
};
static const DebugReg rtc_reg[] = {
    { "CLC", RTC_CLC, NULL, 0 }, {"RELL", RTC_RELL, NULL, 0},
    {"RELH", RTC_RELH, NULL, 0}, {"T14REL", RTC_T14REL, NULL, 0},
    {"T14", RTC_T14, NULL, 0}, {"RTCL", RTC_L, NULL, 0},
    {"RTCH", RTC_H, NULL, 0}, {"ISNC", RTC_ISNC, NULL, 0},
    {"CON", RTC_CON, NULL, 0}, {"GATE", RTC_GATE, NULL, 0},
};
static const DebugRegs rtc_regs = {
    .regs=rtc_reg, .count=ARRAY_SIZE(rtc_reg), .reg_size=2, .addr_digits=4,
};
static bool rtc_access(Pmb7850Rtc *s) {
    return (s->clc & 0x10) && !(s->clc & 1);
}
/* Increment a reloadable counter stage; result is number of carry pulses. */
static uint64_t rtc_stage(uint16_t *counter, uint16_t reload,
                          unsigned width, uint64_t increments) {
    uint32_t limit=1u<<width;
    uint16_t value=*counter & (limit-1);
    reload &= limit-1;
    uint32_t until=limit-value;
    if (increments<until) {
        *counter=value+increments; return 0;
    }
    increments-=until;
    uint32_t period=limit-reload;
    *counter=reload+(increments%period);
    return 1+increments/period;
}
static void rtc_update(Pmb7850Rtc *s) {
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    int64_t delta=MAX(now-s->last,0);
    s->last=now;
    if (!(s->con & 1) || (s->clc & 1)) return;
    uint32_t rate=(s->con & 2) ? 4096 : 32768;
    uint64_t elapsed=(uint64_t)(delta/1000000000LL)*rate;
    uint64_t partial=(uint64_t)(delta%1000000000LL)*rate+s->fraction;
    elapsed+=partial/1000000000ULL;
    s->fraction=partial%1000000000ULL;
    uint64_t carry=rtc_stage(&s->t14,s->t14rel,16,elapsed);
    uint16_t a=s->low & 1023, b=s->low>>10;
    uint16_t c=s->high & 63, d=s->high>>6;
    carry=rtc_stage(&a,s->rell & 1023,10,carry);
    carry=rtc_stage(&b,s->rell>>10,6,carry);
    carry=rtc_stage(&c,s->relh & 63,6,carry);
    rtc_stage(&d,s->relh>>6,10,carry);
    s->low=a|(b<<10);s->high=c|(d<<6);
}
static uint32_t rtc_read(Ifx16Module *module,uint32_t offset) {
    Pmb7850Rtc *s=PMB7850_RTC(module);
    rtc_update(s);
    switch(offset) {
    case RTC_CLC: return s->clc;
    case RTC_CON: return s->con | (rtc_access(s)?0x8000:0);
    case RTC_RELL: return s->rell;
    case RTC_RELH: return s->relh;
    case RTC_T14REL: return s->t14rel;
    case RTC_T14: return s->t14;
    case RTC_L: return s->low;
    case RTC_H: return s->high;
    case RTC_ISNC: return s->isnc;
    case RTC_GATE: return s->gate;
    default:return 0;
    }
}
static void rtc_write(Ifx16Module *module,uint32_t offset,uint32_t value) {
    Pmb7850Rtc *s=PMB7850_RTC(module);
    rtc_update(s);
    if(offset==RTC_CLC) { s->clc=value;return; }
    if(offset==RTC_GATE) { s->gate=value;return; }
    if(!rtc_access(s)) return;
    switch(offset) {
    case RTC_CON:
        s->con=value & 3;
        if(value & 4) --s->t14;
        if(value & 8) ++s->t14;
        s->fraction=0;
        break;
    case RTC_RELL:s->rell=value;break;
    case RTC_RELH:s->relh=value;break;
    case RTC_T14REL:s->t14rel=value;break;
    case RTC_T14:s->t14=value;break;
    case RTC_L:s->low=value;break;
    case RTC_H:s->high=value;break;
    case RTC_ISNC:s->isnc=value;break;
    }
}
static void rtc_reset_hold(Object *obj,ResetType type) {
    Pmb7850Rtc *s=PMB7850_RTC(obj);
    s->last=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->clc=0; s->con=3; s->isnc=0; s->gate=0;
    /* Keep backed-up RTC count and reload across CPU reset. */
}
static void rtc_class_init(ObjectClass *oc,const void *data) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&rtc_regs;mc->read=rtc_read;mc->write=rtc_write;
    RESETTABLE_CLASS(oc)->phases.hold=rtc_reset_hold;
}
static const TypeInfo rtc_type={
    .name=TYPE_PMB7850_RTC,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Rtc),.class_init=rtc_class_init,
};
static void rtc_register_types(void){type_register_static(&rtc_type);}
type_init(rtc_register_types)
