#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Account measured DSP module clock time at an external CGU rate edge.
Keep existing oscillator/PLL source selection unchanged (PLL mapping remains
a hypothesis). Scale a pending compute deadline, not unrelated module polling.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,pairs):
    p=root/path;s=p.read_text()
    for a,b in pairs:
        if s.count(a)!=1:raise RuntimeError((path,a,s.count(a)))
        s=s.replace(a,b,1)
    p.write_text(s)
base="hw/ifx16/mailbox/"
edit(base+"pmb7850_oak_bridge.h",[
    ("    int64_t pace_not_before_ns;","    int64_t pace_not_before_ns;\n    uint64_t cgu_prev_hz;\n    int64_t cgu_cpu_deadline;"),
    ("void pmb7850_oak_clock_req_write(Pmb7850OakBridge *,uint16_t);",
     """void pmb7850_oak_clock_req_write(Pmb7850OakBridge *,uint16_t);
void pmb7850_oak_cgu_before(Pmb7850OakBridge *);
void pmb7850_oak_cgu_after(Pmb7850OakBridge *);
void pmb7850_mailbox_cgu_before(Object *);
void pmb7850_mailbox_cgu_after(Object *);
void pmb7850_cgu_set_mailbox(Object *,Object *);"""),
])
p=root/(base+"pmb7850_oak_bridge.c")
p.write_text(p.read_text()+"""
/* Before changing CORE_CLK, advance using old bit selection.
 * Keep a pending CPU quantum's remaining time at the modeled rate. */
void pmb7850_oak_cgu_before(Pmb7850OakBridge *s)
{
    s->cgu_prev_hz=0;s->cgu_cpu_deadline=0;
    if(!s->real||s->failed||(s->control&1))return;
    advance_clock(s);
    s->cgu_prev_hz=real_clock(s,false);
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if(s->paced&&s->pace_not_before_ns>now)
        s->cgu_cpu_deadline=s->pace_not_before_ns;
    else if(!s->real->stopped&&!rom_wait(s->real)&&timer_pending(s->timer))
        s->cgu_cpu_deadline=timer_expire_time_ns(s->timer);
}
void pmb7850_oak_cgu_after(Pmb7850OakBridge *s)
{
    if(!s->cgu_prev_hz)return;
    uint64_t old=s->cgu_prev_hz,new_hz=real_clock(s,false);
    s->cgu_prev_hz=0;
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    int64_t deadline=s->cgu_cpu_deadline;
    if(deadline>now&&old!=new_hz){
        int64_t adjusted=now+MAX(1,((uint64_t)(deadline-now)*old+new_hz-1)/new_hz);
        if(s->paced&&s->pace_not_before_ns==deadline)s->pace_not_before_ns=adjusted;
        if(timer_pending(s->timer)&&timer_expire_time_ns(s->timer)==deadline)
            timer_mod(s->timer,adjusted);
    }
}
""")
edit(base+"pmb7850_mailbox.c",[
    ("static void mbox_host_irq(void *opaque,unsigned n) {",
     """void pmb7850_mailbox_cgu_before(Object *obj) {
    pmb7850_oak_cgu_before(&PMB7850_MAILBOX(obj)->oak);
}
void pmb7850_mailbox_cgu_after(Object *obj) {
    pmb7850_oak_cgu_after(&PMB7850_MAILBOX(obj)->oak);
}
static void mbox_host_irq(void *opaque,unsigned n) {"""),
])
edit("hw/ifx16/cgu/cgu.c",[
    ('#include "regs.h"','#include "regs.h"\n#include "../mailbox/pmb7850_oak_bridge.h"'),
    ("    uint16_t mod_clk;","    uint16_t mod_clk;\n    Object *mailbox;"),
    ("static void cgu_write(Ifx16Module *module, uint32_t offset, uint32_t value) {\n    Pmb7850Cgu *p = PMB7850_CGU(module);",
     """void pmb7850_cgu_set_mailbox(Object *obj,Object *mailbox){
    PMB7850_CGU(obj)->mailbox=mailbox;
}
static void cgu_write(Ifx16Module *module, uint32_t offset, uint32_t value) {
    Pmb7850Cgu *p = PMB7850_CGU(module);
    bool rate_change=false;"""),
    ("        case CGU_CORE_CLK:\n            p->core_clk = value;",
     """        case CGU_CORE_CLK:
            rate_change=p->mailbox&&((p->core_clk^value)&3);
            if(rate_change)pmb7850_mailbox_cgu_before(p->mailbox);
            p->core_clk = value;"""),
    ("    cgu_update(p);\n}\n\nstatic void cgu_reset_hold",
     "    cgu_update(p);\n    if(rate_change)pmb7850_mailbox_cgu_after(p->mailbox);\n}\n\nstatic void cgu_reset_hold"),
])
edit("hw/ifx16/soc/soc.c",[
    ('    if (has_module(soc, "TPU") && has_module(soc, "MAILBOX"))\n        pmb7850_tpu_set_mailbox(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"MAILBOX")));',
     '    if (has_module(soc, "TPU") && has_module(soc, "MAILBOX"))\n        pmb7850_tpu_set_mailbox(OBJECT(soc_get_module(soc,"TPU")),OBJECT(soc_get_module(soc,"MAILBOX")));\n    if (has_module(soc,"CGU")&&has_module(soc,"MAILBOX"))\n        pmb7850_cgu_set_mailbox(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"MAILBOX")));'),
])
