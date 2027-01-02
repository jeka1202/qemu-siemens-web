#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in PMB7850 module-clock divider measured by upstream physical tests.

egold-dev 1fbfd7e6 unit/clock/test.c, unit/dsp/clock.c and unit/i2c/test.c;
qemu-pmb887x 3bc5ffb25 cgu.c. CORE_CLK.MODULE_CLK bit15 selects
26 MHz or 13 MHz independently of PLL. CPU clock unchanged.
Propagate to existing peripheral clock outputs and local TPU at clock edge.
Synchronize DSP module time when bit15 changes in the previous measured
PLL mode; no extrapolation of DSP PLL with MODULE_CLK=DIV1.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
cgu="hw/ifx16/cgu/cgu.c"
edit(cgu,'    uint64_t period = CLOCK_PERIOD_FROM_HZ(p->xtal);',r'''    uint64_t period = CLOCK_PERIOD_FROM_HZ(p->xtal);
    bool module_measured=g_strcmp0(g_getenv("EGOLD_CGU_MEASURED_MODULE_CLK"),"1")==0;
    bool div2=!(p->core_clk&0x8000);
    uint64_t module_period=(module_measured&&div2)?period*2:period;''')
edit(cgu,"clock_update(p->capcom, period * capcom_dividers[capcom_selection]);",
     "clock_update(p->capcom, module_period * capcom_dividers[capcom_selection]);")
edit(cgu,"clock_update(p->osc, period);","clock_update(p->osc, module_period);")
edit(cgu,"clock_update(p->asc0, p->mod_clk & CGU_MOD_CLK_ASC0 ? period : period * 2);",
     "clock_update(p->asc0, p->mod_clk & CGU_MOD_CLK_ASC0 ? module_period : module_period * 2);")
edit(cgu,"clock_update(p->gpt, p->mod_clk & CGU_MOD_CLK_GPT ? period : period * 4);",r'''clock_update(p->gpt, p->mod_clk & CGU_MOD_CLK_GPT ? module_period : module_period * 4);
    if(module_measured||g_strcmp0(g_getenv("EGOLD_CGU_MODULE_CLK_OBSERVE"),"1")==0){
        static uint32_t counts[2][2];
        uint32_t *n=&counts[module_measured][div2];
        if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-cgu-module-clock ns=%" PRId64 " div2=%u hz=%u measured=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),(unsigned)div2,
            p->xtal/(module_measured&&div2?2:1),(unsigned)module_measured,*n);
    }''')
# The previously added DSP candidate depends on bit15 as well as PLL bits:
# account for old rate at this edge whenever that candidate is active.
edit(cgu,"rate_change=p->mailbox&&((p->core_clk^value)&3);",r'''rate_change=p->mailbox&&((p->core_clk^value)&
                (g_strcmp0(g_getenv("EGOLD_DSP_PLL_MEASURED_MODULES"),"1")==0?0x8003:3));''')
edit(cgu,"    pmb7850_tpu_clock_select(tpu,(p->core_clk&3)==3);",
     "    pmb7850_tpu_clock_select(tpu,(p->core_clk&3)==3);\n    pmb7850_tpu_module_select(tpu,!(p->core_clk&0x8000));")
edit(cgu,"            if(p->tpu&&((p->core_clk^value)&3))pmb7850_tpu_clock_select(p->tpu,(value&3)==3);",
     "            if(p->tpu&&((p->core_clk^value)&3))pmb7850_tpu_clock_select(p->tpu,(value&3)==3);\n            if(p->tpu&&((p->core_clk^value)&0x8000))pmb7850_tpu_module_select(p->tpu,!(value&0x8000));")
h="hw/ifx16/mailbox/pmb7850_oak_bridge.h"
edit(h,"void pmb7850_tpu_clock_select(Object *,bool);","void pmb7850_tpu_clock_select(Object *,bool);\nvoid pmb7850_tpu_module_select(Object *,bool);")
tpu="hw/ifx16/tpu/pmb7850_tpu.c"
edit(tpu,"    bool pll_connected;","    bool pll_connected,module_div2;")
edit(tpu,"    if(s->measured&&s->pll_connected&&g_strcmp0(g_getenv(\"EGOLD_TPU_NORMAL_FRAME\"),\"1\")==0)return 13;",
     "    if(s->measured&&g_strcmp0(g_getenv(\"EGOLD_CGU_MEASURED_MODULE_CLK\"),\"1\")==0)return s->module_div2?13:26;\n    if(s->measured&&s->pll_connected&&g_strcmp0(g_getenv(\"EGOLD_TPU_NORMAL_FRAME\"),\"1\")==0)return 13;")
edit(tpu,"static void callback(void *opaque) {",r'''void pmb7850_tpu_module_select(Object *obj,bool div2){
    Pmb7850Tpu *s=PMB7850_TPU(obj);
    if(s->module_div2==div2)return;
    advance(s);
    s->module_div2=div2;
    schedule(s);
}
static void callback(void *opaque) {''')
edit(tpu,"    s->pll_connected=false;memset(s->frame_clock_counts,0,sizeof(s->frame_clock_counts));",
     "    s->pll_connected=false;s->module_div2=true;memset(s->frame_clock_counts,0,sizeof(s->frame_clock_counts));")
