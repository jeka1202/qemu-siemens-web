#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in documented CPUH gate for C55's 26 MHz reference clock.

Panasonic EB-X400 service manual p.19 identifies PLLUP, SWCLK and
CPUH (52 MHz CPU/serial operation). Physical C60 confirms divider
0=1, 1=2 in oscillator mode. Do not extrapolate other divider fields,
a 13 MHz board input, serial clock or PLL lock behavior.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/cgu/cgu.c";s=p.read_text()
a=r'''    bool pll=(p->core_clk & 1)!=0;
    uint64_t core_period=(pll&&p->pll52)?CLOCK_PERIOD_FROM_HZ(52000000):period;
    clock_update(p->core, core_divider ? core_period * 2 : core_period);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-cgu: ns=%" PRId64 " pll=%u dsp_pll=%u divider=%u core_hz=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),pll,(p->core_clk&2)!=0,
        core_divider>1?2:core_divider,
        (pll&&p->pll52?52000000:p->xtal)/(core_divider?2:1));'''
b=r'''    bool pll=(p->core_clk & 1)!=0;
    bool connected=(p->core_clk&3)==3,cpuh=(p->core_clk&0x40)!=0;
    bool input26=p->xtal==26000000&&!(p->core_clk&0x8000);
    bool documented=g_strcmp0(g_getenv("EGOLD_CGU_DOCUMENTED_CPUH"),"1")==0;
    bool eligible=connected&&cpuh&&input26&&core_divider<=1;
    bool use52=documented?eligible:(pll&&p->pll52);
    unsigned base_hz=use52?52000000:p->xtal;
    uint64_t core_period=use52?CLOCK_PERIOD_FROM_HZ(52000000):period;
    clock_update(p->core, core_divider ? core_period * 2 : core_period);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-cgu: ns=%" PRId64 " pll=%u dsp_pll=%u divider=%u core_hz=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),pll,(p->core_clk&2)!=0,
        core_divider>1?2:core_divider,base_hz/(core_divider?2:1));
    if(documented||g_strcmp0(g_getenv("EGOLD_CGU_CPUH_OBSERVE"),"1")==0){
        unsigned div=core_divider>1?2:core_divider;
        unsigned state=(connected<<0)|(cpuh<<1)|(input26<<2)|(div<<3)|(documented<<5)|(pll<<6);
        static unsigned last=UINT_MAX;
        if(state!=last){
            last=state;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-cgu-doc-cpuh ns=%" PRId64 " pll_up=%u connected=%u cpuh=%u input26=%u divider=%u eligible=%u documented=%u hz=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),(unsigned)pll,(unsigned)connected,
                (unsigned)cpuh,(unsigned)input26,div,(unsigned)eligible,(unsigned)documented,
                base_hz/(core_divider?2:1));
        }
    }'''
assert s.count(a)==1,s.count(a)
p.write_text(s.replace(a,b,1))
