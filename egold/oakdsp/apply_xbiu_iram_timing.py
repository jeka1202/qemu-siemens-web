#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measured XBIU 600ns pending read for directly mapped internal MCU RAM.

Physical egold-dev 1fbfd7e6 unit/dsp/xbiu.c and upstream QEMU 3bc5ffb25.
Only aligned direct IRAM word reads, not mirrors, external flash, writes,
or other registers. No guessed completion data. QEMU timer uses virtual
time; paced execution quantizes observations within its instruction quantum.
"""
from pathlib import Path
import sys
base=Path(sys.argv[1])/"hw/ifx16/mailbox"
def edit(name,a,b):
    p=base/name;s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
h="pmb7850_dsp.h";c="pmb7850_dsp.c";b="pmb7850_oak_bridge.c";bh="pmb7850_oak_bridge.h"
edit(h,"    uint16_t xbiu_ctrl,xbiu_low,xbiu_high,xbiu_data;",r'''    uint16_t xbiu_ctrl,xbiu_low,xbiu_high,xbiu_data;
    bool measured_xbiu_iram,xbiu_iram_last,xbiu_pending,xbiu_failed;
    uint32_t xbiu_pending_address;
    int64_t xbiu_deadline_ns;
    int64_t (*xbiu_now_ns)(void *);
    void (*xbiu_schedule)(void *,int64_t);
    void (*xbiu_observe)(void *,unsigned);
    void *xbiu_timing_opaque;''')
edit(h,"void pmb7850_dsp_reset(PMB7850DSP *);","void pmb7850_dsp_reset(PMB7850DSP *);\nvoid pmb7850_dsp_xbiu_update(PMB7850DSP *);")
edit(c,"static bool peripheral_read(PMB7850DSP *s,uint16_t a,uint16_t *v) {",r'''static void xbiu_event(PMB7850DSP *s,unsigned event){
    if(s->xbiu_observe)s->xbiu_observe(s->xbiu_timing_opaque,event);
}
void pmb7850_dsp_xbiu_update(PMB7850DSP *s){
    if(!s->xbiu_pending||!s->xbiu_now_ns||
       s->xbiu_now_ns(s->xbiu_timing_opaque)<s->xbiu_deadline_ns)return;
    uint16_t data=s->xbiu_data;
    s->xbiu_pending=false;
    if(!s->mcu_transfer||!s->mcu_transfer(s->mcu_opaque,s->xbiu_pending_address,3,&data)){
        s->xbiu_failed=true;
        return;
    }
    s->xbiu_data=data;s->xbiu_ctrl&=~1;
    xbiu_event(s,3);
}
static bool peripheral_read(PMB7850DSP *s,uint16_t a,uint16_t *v) {''')
edit(c,"    else if(a==0xe590)*v=s->xbiu_ctrl;",r'''    else if(a==0xe590){
        pmb7850_dsp_xbiu_update(s);
        if(s->xbiu_failed)return false;
        if(s->xbiu_iram_last){
            xbiu_event(s,1);
            if(s->xbiu_ctrl&1)xbiu_event(s,2);
        }
        *v=s->xbiu_ctrl;
    }''')
edit(c,"    else if(a==0xe593)*v=s->xbiu_data;",r'''    else if(a==0xe593){
        pmb7850_dsp_xbiu_update(s);
        if(s->xbiu_failed)return false;
        *v=s->xbiu_data;
    }''')
edit(c,r'''        uint16_t ctrl=v&7;
        if(ctrl&1){
            uint32_t address=((uint32_t)s->xbiu_high<<16)|s->xbiu_low;
            unsigned instruction=(ctrl>>1)&3;
            uint16_t data=s->xbiu_data;''',r'''        uint16_t ctrl=v&7;
        pmb7850_dsp_xbiu_update(s);
        if(s->xbiu_failed)return false;
        if(s->xbiu_pending){
            /* Overlapping control writes were not measured; fail explicitly. */
            xbiu_event(s,4);return false;
        }
        if(ctrl&1){
            uint32_t address=((uint32_t)s->xbiu_high<<16)|s->xbiu_low;
            unsigned instruction=(ctrl>>1)&3;
            uint16_t data=s->xbiu_data;
            s->xbiu_iram_last=instruction==3&&address>=0xf600&&address<=0xfdfe&&!(address&1);
            if(s->xbiu_iram_last){
                xbiu_event(s,0);
                if(s->measured_xbiu_iram&&s->xbiu_now_ns&&s->xbiu_schedule){
                    s->xbiu_pending=true;s->xbiu_pending_address=address;
                    s->xbiu_ctrl=ctrl;
                    s->xbiu_deadline_ns=s->xbiu_now_ns(s->xbiu_timing_opaque)+600;
                    s->xbiu_schedule(s->xbiu_timing_opaque,s->xbiu_deadline_ns);
                    return true;
                }
            }''')
edit(c,"    s->xbiu_ctrl=s->xbiu_low=s->xbiu_high=s->xbiu_data=0;",
     "    s->xbiu_ctrl=s->xbiu_low=s->xbiu_high=s->xbiu_data=0;\n    s->xbiu_iram_last=s->xbiu_pending=s->xbiu_failed=false;s->xbiu_deadline_ns=0;")
edit(c,"OakResult pmb7850_dsp_step(PMB7850DSP *s){","OakResult pmb7850_dsp_step(PMB7850DSP *s){\n    pmb7850_dsp_xbiu_update(s);\n    if(s->xbiu_failed)return OAK_MEMORY_FAULT;")
edit(bh,"    QEMUTimer *timer;","    QEMUTimer *timer,*xbiu_timer;")
edit(b,"        if(s->timer)timer_del(s->timer);\n        pmb7850_dsp_reset(s->real);",
     "        if(s->timer)timer_del(s->timer);\n        if(s->xbiu_timer)timer_del(s->xbiu_timer);\n        pmb7850_dsp_reset(s->real);")
edit(b,"bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)",r'''static int64_t xbiu_now(void *opaque){
    (void)opaque;
    return qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
}
static void xbiu_schedule(void *opaque,int64_t deadline){
    Pmb7850OakBridge *s=opaque;
    timer_mod(s->xbiu_timer,deadline);
}
static void xbiu_complete(void *opaque){
    Pmb7850OakBridge *s=opaque;
    if(s->real)pmb7850_dsp_xbiu_update(s->real);
}
static void xbiu_observe(void *opaque,unsigned event){
    Pmb7850OakBridge *s=opaque;
    bool enabled=s->real->measured_xbiu_iram;
    static uint32_t counts[2][5];
    uint32_t *n=&counts[enabled][event];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-xbiu-iram ns=%" PRId64 " event=%u measured=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,(unsigned)enabled,*n);
}
bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)''')
edit(b,"        s->timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,run_timer,s);",r'''        s->timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,run_timer,s);
        s->real->measured_xbiu_iram=g_strcmp0(g_getenv("EGOLD_DSP_MEASURED_XBIU_IRAM"),"1")==0;
        if(s->real->measured_xbiu_iram){
            s->xbiu_timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,xbiu_complete,s);
            s->real->xbiu_now_ns=xbiu_now;s->real->xbiu_schedule=xbiu_schedule;
        }
        if(s->real->measured_xbiu_iram||g_strcmp0(g_getenv("EGOLD_DSP_XBIU_IRAM_OBSERVE"),"1")==0)
            s->real->xbiu_observe=xbiu_observe;
        s->real->xbiu_timing_opaque=s;''')
