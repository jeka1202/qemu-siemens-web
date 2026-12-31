#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional physical E-Gold stopped-timer software comparison timing.

egold-dev bcfd81f unit/capcom/compare.c documents comparison on a
clock after a timer write, once per 32 oscillator clocks at the default
26 MHz / 4 CAPCOM clock. The pinned upstream kernel compares instantly.
Limit the candidate to otherwise matching writes to a stopped timer.
Use the existing free-running module prescaler phase (8 module clocks)
and schedule the comparison without modifying counters or interrupt state.
No impact on default / non-E-Gold mode; normal running matches unchanged.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])/"hw/ifx/capcom"
def edit(name,a,b):
    p=root/name
    s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("capcom-kernel.h","    QEMUTimer *event_timer;",
     "    QEMUTimer *event_timer;\n    int64_t egold_stopped_compare_ns[CAPCOM_TIMER_COUNT];")
edit("capcom-kernel.c",'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"')
edit("capcom-kernel.c","static void capcom_advance(IfxCapcomKernel *p, int64_t now_ns) {",r'''
static void egold_stopped_compare_count(unsigned kind) {
    if(g_strcmp0(g_getenv("EGOLD_CAPCOM_STOPPED_OBSERVE"),"1"))return;
    static uint32_t counts[3];
    uint32_t *n=&counts[kind];
    if(*n!=UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-capcom-stopped-compare ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),kind,*n);
}
static void capcom_advance(IfxCapcomKernel *p, int64_t now_ns) {''')
edit("capcom-kernel.c","    uint32_t changed = (previous ^ p->out) & p->edge_pairs;",
     """    bool delayed_compare=false;
    for(unsigned i=0;i<CAPCOM_TIMER_COUNT;i++){
        if(p->egold_stopped_compare_ns[i]&&p->egold_stopped_compare_ns[i]<=now_ns){
            p->egold_stopped_compare_ns[i]=0;
            if(!p->timers[i].is_running&&p->clock_hz){
                if(capcom_matching_channels(p,i))egold_stopped_compare_count(2);
                capcom_timer_event(p,i,false);
                delayed_compare=true;
            }
        }
    }
    if(delayed_compare)capcom_pwm_outputs_update(p,now_ns);
    uint32_t changed = (previous ^ p->out) & p->edge_pairs;""")
edit("capcom-kernel.c","    int64_t deadline_ns = -1;\n\n    for (unsigned timer_index = 0; timer_index < CAPCOM_TIMER_COUNT; timer_index++) {",
     """    int64_t deadline_ns = -1;
    for(unsigned i=0;i<CAPCOM_TIMER_COUNT;i++){
        int64_t pending=p->egold_stopped_compare_ns[i];
        if(pending&& (deadline_ns<0||pending<deadline_ns))deadline_ns=pending;
    }

    for (unsigned timer_index = 0; timer_index < CAPCOM_TIMER_COUNT; timer_index++) {""")
edit("capcom-kernel.c","void ifx_capcom_kernel_write(IfxCapcomKernel *p, uint32_t offset, uint32_t value) {",r'''
static void egold_timer_write_compare(IfxCapcomKernel *p,unsigned i){
    if(!p->compares_timer_writes)return;
    bool stopped=!p->timers[i].is_running;
    bool matches=stopped&&capcom_matching_channels(p,i);
    if(stopped)egold_stopped_compare_count(0);
    if(matches)egold_stopped_compare_count(1);
    if(matches&&!g_strcmp0(g_getenv("EGOLD_CAPCOM_STOPPED_DELAY"),"1")){
        int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        capcom_prescaler_sync(p,now);
        if(p->clock_hz){
            uint64_t period=8ULL*NANOSECONDS_PER_SECOND;
            uint64_t remain=period-(p->prescaler_nanoclocks%period);
            int64_t due=now+MAX(1ULL,DIV_ROUND_UP(remain,p->clock_hz));
            if(!p->egold_stopped_compare_ns[i]||due<p->egold_stopped_compare_ns[i])
                p->egold_stopped_compare_ns[i]=due;
            return;
        }
    }
    capcom_timer_event(p,i,false);
}
void ifx_capcom_kernel_write(IfxCapcomKernel *p, uint32_t offset, uint32_t value) {''')
for i in range(2):
    edit("capcom-kernel.c",f"            if (p->compares_timer_writes)\n                capcom_timer_event(p, {i}, false);",
         f"            egold_timer_write_compare(p, {i});")
edit("capcom-kernel.c","    timer_del(p->event_timer);\n    p->t01con = 0;",
     "    timer_del(p->event_timer);\n    memset(p->egold_stopped_compare_ns,0,sizeof(p->egold_stopped_compare_ns));\n    p->t01con = 0;")
