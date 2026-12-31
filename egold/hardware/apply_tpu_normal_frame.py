#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experimental normal-frame clock selection for same-chip TPU.

Physical C60 reset test measures 26MHz/6. Panasonic EB-X400 p.23
documents normal 10000 ticks per 4.615ms on PMB7850. The connection
to PLLUP+SWCLK is a hypothesis, not a measured register mapping.
Keep reset/oscillator rate, preserve fractional time over clock edges.
Only enable on actual C55 if a PLL-connected 10000-tick frame is seen.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
tpu="hw/ifx16/tpu/pmb7850_tpu.c"
edit(tpu,"    uint32_t group_frame_mask;","    uint32_t group_frame_mask;\n    bool pll_connected;\n    uint64_t frame_clock_counts[2][3];")
edit(tpu,"static unsigned rate(Pmb7850Tpu *s){return s->measured?26:13;}",r'''static unsigned rate(Pmb7850Tpu *s){
    if(s->measured&&s->pll_connected&&g_strcmp0(g_getenv("EGOLD_TPU_NORMAL_FRAME"),"1")==0)return 13;
    return s->measured?26:13;
}
static void frame_clock_observe(Pmb7850Tpu *s,uint32_t period){
    if(!s->measured||(g_strcmp0(g_getenv("EGOLD_TPU_FRAME_OBSERVE"),"1")!=0&&
        g_strcmp0(g_getenv("EGOLD_TPU_NORMAL_FRAME"),"1")!=0))return;
    unsigned cat=period==10000?0:period==20000?1:2;
    uint64_t n=++s->frame_clock_counts[s->pll_connected][cat];
    if(n<=4||(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-tpu-frame-clock ns=%" PRId64 " pll=%u period_class=%u rate=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),(unsigned)s->pll_connected,cat,rate(s),n);
}''')
edit(tpu,"        if(s->count==period) {\n            s->count=0;","        if(s->count==period) {\n            frame_clock_observe(s,period);\n            s->count=0;")
edit(tpu,"static void callback(void *opaque) {",r'''void pmb7850_tpu_clock_select(Object *obj,bool connected){
    Pmb7850Tpu *s=PMB7850_TPU(obj);
    if(s->pll_connected==connected)return;
    advance(s); /* Charge elapsed time using old selection. */
    s->pll_connected=connected;
    schedule(s);
}
static void callback(void *opaque) {''')
edit(tpu,"    memset(s->group_counts,0,sizeof(s->group_counts));s->group_frame_mask=0;","    memset(s->group_counts,0,sizeof(s->group_counts));s->group_frame_mask=0;\n    s->pll_connected=false;memset(s->frame_clock_counts,0,sizeof(s->frame_clock_counts));")
h="hw/ifx16/mailbox/pmb7850_oak_bridge.h"
edit(h,"void pmb7850_cgu_set_mailbox(Object *,Object *);","void pmb7850_cgu_set_mailbox(Object *,Object *);\nvoid pmb7850_cgu_set_tpu(Object *,Object *);\nvoid pmb7850_tpu_clock_select(Object *,bool);")
cgu="hw/ifx16/cgu/cgu.c"
edit(cgu,"    Object *mailbox;","    Object *mailbox,*tpu;")
edit(cgu,"static void cgu_write(Ifx16Module *module, uint32_t offset, uint32_t value) {",r'''void pmb7850_cgu_set_tpu(Object *obj,Object *tpu){
    Pmb7850Cgu *p=PMB7850_CGU(obj);
    p->tpu=tpu;
    pmb7850_tpu_clock_select(tpu,(p->core_clk&3)==3);
}
static void cgu_write(Ifx16Module *module, uint32_t offset, uint32_t value) {''')
edit(cgu,"            if(rate_change)pmb7850_mailbox_cgu_before(p->mailbox);\n            p->core_clk = value;","            if(rate_change)pmb7850_mailbox_cgu_before(p->mailbox);\n            if(p->tpu&&((p->core_clk^value)&3))pmb7850_tpu_clock_select(p->tpu,(value&3)==3);\n            p->core_clk = value;")
soc="hw/ifx16/soc/soc.c"
edit(soc,'        pmb7850_cgu_set_mailbox(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"MAILBOX")));',r'''        pmb7850_cgu_set_mailbox(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"MAILBOX")));
    if (has_module(soc,"CGU")&&has_module(soc,"TPU"))
        pmb7850_cgu_set_tpu(OBJECT(soc_get_module(soc,"CGU")),OBJECT(soc_get_module(soc,"TPU")));''')
