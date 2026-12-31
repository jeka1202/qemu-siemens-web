#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe documented CGURST SIMRST/RTCRST and optional RTC-control reset.

Panasonic EB-X400 p.19 names CGURST bits1/2; C60 measurements identify
the same EFE0 DSPRST/DSPSLOW register. Actual C55 reset semantics beyond
field names are not measured. The RTC candidate reuses existing control
reset semantics while preserving backed timer state; no SIM state is
synthesized, no firmware checks or data are changed.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
mb="hw/ifx16/mailbox/pmb7850_mailbox.c"
edit(mb,"    qemu_irq dsp_irq[3];","    qemu_irq dsp_irq[3];\n    Object *rtc;\n    uint8_t cgurst_extra;\n    uint64_t cgurst_counts[6];")
edit(mb,"static uint32_t mbox_read(Ifx16Module *module,uint32_t offset) {",r'''static bool rtc_reset_candidate(void){
    return g_strcmp0(g_getenv("EGOLD_CGURST_RTC_RESET"),"1")==0;
}
static void cgurst_observe(Pmb7850Mailbox *s,unsigned cat){
    if(!rtc_reset_candidate()&&g_strcmp0(g_getenv("EGOLD_CGURST_OBSERVE"),"1")!=0)return;
    uint64_t n=++s->cgurst_counts[cat];
    if(n<=4||(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-cgurstat ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
static uint16_t cgurst_read(Pmb7850Mailbox *s){
    if(s->cgurst_extra&2)cgurst_observe(s,4);
    if(s->cgurst_extra&4)cgurst_observe(s,5);
    return s->oak.control|(rtc_reset_candidate()?(s->cgurst_extra&4):0);
}
static void cgurst_write(Pmb7850Mailbox *s,uint16_t value){
    uint8_t previous=s->cgurst_extra,next=value&6;
    if((previous^next)&2)cgurst_observe(s,(next&2)?0:1);
    if((previous^next)&4){
        cgurst_observe(s,(next&4)?2:3);
        if(rtc_reset_candidate()&&s->rtc)pmb7850_rtc_cgu_reset(s->rtc,!!(next&4));
    }
    s->cgurst_extra=next;
    pmb7850_oak_control_write(&s->oak,value);
}
void pmb7850_mailbox_set_rtc(Object *obj,Object *rtc){
    PMB7850_MAILBOX(obj)->rtc=rtc;
}
static uint32_t mbox_read(Ifx16Module *module,uint32_t offset) {''')
edit(mb,"case MBOX_DSP_CTRL:return s->oak.control;","case MBOX_DSP_CTRL:return cgurst_read(s);")
edit(mb,"case MBOX_DSP_CTRL:pmb7850_oak_control_write(&s->oak,value);break;","case MBOX_DSP_CTRL:cgurst_write(s,value);break;")
edit(mb,"    s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;","    s->command=s->select=s->busy=s->pulse=0;s->ready_ns=0;\n    s->cgurst_extra=0;memset(s->cgurst_counts,0,sizeof(s->cgurst_counts));")
h="hw/ifx16/mailbox/pmb7850_oak_bridge.h"
edit(h,"void pmb7850_tpu_clock_select(Object *,bool);","void pmb7850_tpu_clock_select(Object *,bool);\nvoid pmb7850_mailbox_set_rtc(Object *,Object *);\nvoid pmb7850_rtc_cgu_reset(Object *,bool);")
rtc="hw/ifx16/rtc/pmb7850_rtc.c"
edit(rtc,'#include "qemu/host-utils.h"','#include "qemu/host-utils.h"\n#include "qemu/log.h"\n#include "../mailbox/pmb7850_oak_bridge.h"')
edit(rtc,"    uint16_t t14, t14rel, rell, relh, low, high, gate;","    uint16_t t14, t14rel, rell, relh, low, high, gate;\n    bool cgu_reset_held;\n    uint64_t cgu_counts[4];")
edit(rtc,"static uint32_t rtc_read(Ifx16Module *module,uint32_t offset) {",r'''static void rtc_cgu_observe(Pmb7850Rtc *s,bool write){
    if(g_strcmp0(g_getenv("EGOLD_CGURST_OBSERVE"),"1")!=0&&
       g_strcmp0(g_getenv("EGOLD_CGURST_RTC_RESET"),"1")!=0)return;
    unsigned cat=(write?1:0)+(s->cgu_reset_held?2:0);
    uint64_t n=++s->cgu_counts[cat];
    if(n<=4||(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-cgurstat ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),6+cat,n);
}
static uint32_t rtc_read(Ifx16Module *module,uint32_t offset) {''')
edit(rtc,"    rtc_update(s);\n    switch(offset) {","    rtc_update(s);rtc_cgu_observe(s,false);\n    switch(offset) {")
edit(rtc,"    rtc_update(s);\n    if(offset==RTC_CLC)","    rtc_update(s);rtc_cgu_observe(s,true);\n    if(s->cgu_reset_held)return;\n    if(offset==RTC_CLC)")
edit(rtc,"    s->clc=0; s->con=3; s->isnc=0; s->gate=0;","    s->clc=0; s->con=3; s->isnc=0; s->gate=0;\n    s->cgu_reset_held=false;")
edit(rtc,"static void rtc_class_init(ObjectClass *oc,const void *data) {",r'''/* Candidate only: reset control logic while backed counter remains. */
void pmb7850_rtc_cgu_reset(Object *obj,bool held){
    Pmb7850Rtc *s=PMB7850_RTC(obj);
    if(s->cgu_reset_held==held)return;
    rtc_update(s);
    if(held)rtc_reset_hold(obj,RESET_TYPE_COLD);
    s->cgu_reset_held=held;
}
static void rtc_class_init(ObjectClass *oc,const void *data) {''')
soc="hw/ifx16/soc/soc.c"
edit(soc,'        pmb7850_cgu_set_tpu(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"TPU")));',r'''        pmb7850_cgu_set_tpu(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"TPU")));
    if (has_module(soc,"MAILBOX")&&has_module(soc,"RTC"))
        pmb7850_mailbox_set_rtc(OBJECT(soc_get_module(soc,"MAILBOX")),OBJECT(soc_get_module(soc,"RTC")));''')
