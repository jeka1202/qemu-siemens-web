#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measured PMC DSP clock-request gate, disabled by default.

egold-dev 1fbfd7e6 unit/dsp/clock.c: CLK_REQ.DSP bit2 stops/resumes core,
MCU interrupt while absent is lost. Match chip-reset CGU default DSP
request and preserve the gate across DSP-only reset. Keep module clocks
and existing peripheral reset behavior separate. Paced core resumes at
its saved quantum deadline; not instruction-cycle exact.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1]);base="hw/ifx16/mailbox/"
def edit(name,a,b):
    p=root/(base+name);s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
c="pmb7850_oak_bridge.c";h="pmb7850_oak_bridge.h"
edit(h,"    uint16_t control, clock_req;","    uint16_t control, clock_req;\n    bool gate_request_explicit;\n    int64_t gate_remaining_ns;")
edit(c,"static uint64_t real_clock(Pmb7850OakBridge *s,bool module)",r'''static bool measured_clock_gate(void){
    return g_strcmp0(g_getenv("EGOLD_DSP_MEASURED_CLOCK_GATE"),"1")==0;
}
static void observe_clock_gate(unsigned event){
    bool enabled=measured_clock_gate();
    if(!enabled&&g_strcmp0(g_getenv("EGOLD_DSP_CLOCK_GATE_OBSERVE"),"1")!=0)return;
    static uint32_t counts[2][4];
    uint32_t *n=&counts[enabled][event];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-clock-gate ns=%" PRId64 " event=%u measured=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,(unsigned)enabled,*n);
}
static uint64_t real_clock(Pmb7850OakBridge *s,bool module)''')
edit(c,"s->control=0;s->clock_req=0;s->failed=false;s->startup_reported=false;s->running=false;",
     "s->control=0;s->clock_req=measured_clock_gate()?4:0;s->real->clock_requests=s->clock_req;\n        s->gate_request_explicit=false;s->gate_remaining_ns=0;\n        s->failed=false;s->startup_reported=false;s->running=false;")
edit(c,"        advance_clock(s);\n        for(unsigned n=0;n<3;n++)if(s->real->irq_flags[n]&s->real->irq_enable[n])s->real->stopped=false;",r'''        advance_clock(s);
        bool pending=false;
        for(unsigned n=0;n<3;n++)pending|=(s->real->irq_flags[n]&s->real->irq_enable[n])!=0;
        if(!(s->clock_req&4)&&s->gate_request_explicit&&
            (pending||(!s->real->stopped&&!rom_wait(s->real))))observe_clock_gate(2);
        if(measured_clock_gate()&&!(s->clock_req&4)){
            if(modules_running(s))timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+100000);
            else if(s->timer)timer_del(s->timer);
            s->running=false;
            return;
        }
        if(pending)s->real->stopped=false;''')
edit(c,"    if(!s->real)return;\n    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);",r'''    if(!s->real)return;
    if(measured_clock_gate()&&!(s->clock_req&4)){
        if(rising&15)observe_clock_gate(3);
        return;
    }
    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);''')
edit(c,"    s->clock_req=v&7;\n    s->real->clock_requests=s->clock_req;",r'''    bool requested=(v&4)!=0,was=(s->clock_req&4)!=0;
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->gate_request_explicit=true;observe_clock_gate(requested?1:0);
    if(measured_clock_gate()&&requested!=was){
        if(!requested)s->gate_remaining_ns=MAX(0,s->pace_not_before_ns-now);
        else s->pace_not_before_ns=now+s->gate_remaining_ns;
    }
    s->clock_req=v&7;
    s->real->clock_requests=s->clock_req;''')
edit(c,"    if(!held&&(v&1))pmb7850_oak_reset(s);",r'''    if(!held&&(v&1)){
        uint16_t req=s->clock_req;bool explicit_req=s->gate_request_explicit;
        pmb7850_oak_reset(s);
        if(measured_clock_gate()){
            s->clock_req=req;s->real->clock_requests=req;
            s->gate_request_explicit=explicit_req;
        }
    }''')
