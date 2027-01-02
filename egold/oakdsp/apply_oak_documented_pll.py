#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional same-silicon Panasonic X400 documented PLL-connected DSP core rates.

Source: Panasonic EB-X400 service manual, section 5.2.3, printed p.5-6.
The CLKCTRL/CGURST fields match separately measured E-GOLD register locations.
Keep measured C60 oscillator mode and existing module-clock relation unchanged.
Additional independent optional measured module rate follows egold-dev 1fbfd7e6
unit/dsp/clock.c, only in the tested PLL-connected MODULE_CLK=DIV2 case.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/mailbox/pmb7850_oak_bridge.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit(r'''    /* Oscillator 26 MHz measured after reset; PLL selection assumes
     * 78 MHz nominal. With DIV2, measured core/2 and modules*2/3. */
    uint64_t base=(clk&3)==3?78000000:26000000;
    if(s->control&0x8000)return module?base*2/3:base/2;
    return base;''',r'''    bool pll=(clk&3)==3,slow=(s->control&0x8000)!=0;
    bool documented=g_strcmp0(g_getenv("EGOLD_DSP_PLL_DOCUMENTED"),"1")==0;
    uint64_t base=pll?78000000:26000000;
    /* Preserve physical oscillator-mode measurements and the existing
     * peripheral rate hypothesis. Change only the PLL-connected core. */
    uint64_t hz=slow?(module?base*2/3:base/2):base;
    if(pll&&documented&&!module)hz=slow?78000000:104000000;
    /* egold-dev 1fbfd7e6 unit/dsp/clock.c: with MODULE_CLK=DIV2
     * and PLL connected, module clock is 4 * 26 MHz in both core modes.
     * No extrapolation to PLL while MODULE_CLK=DIV1. */
    bool measured_modules=g_strcmp0(g_getenv("EGOLD_DSP_PLL_MEASURED_MODULES"),"1")==0;
    bool eligible=pll&&!(clk&0x8000);
    if(module&&measured_modules&&eligible)hz=104000000;
    if(module&&(measured_modules||g_strcmp0(g_getenv("EGOLD_DSP_PLL_MODULE_OBSERVE"),"1")==0)){
        unsigned mode=(pll?2:0)+(slow?1:0),div1=(clk&0x8000)!=0;
        static uint32_t counts[2][4][2];
        uint32_t *n=&counts[measured_modules][mode][div1];
        if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-module-rate ns=%" PRId64 " mode=%u div1=%u hz=%" PRIu64 " measured=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),mode,div1,hz,(unsigned)measured_modules,*n);
    }
    if(!module&&(documented||g_strcmp0(g_getenv("EGOLD_DSP_PLL_OBSERVE"),"1")==0)){
        unsigned mode=(pll?2:0)+(slow?1:0);
        static uint32_t counts[2][4];
        uint32_t *n=&counts[documented][mode];
        if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-pll-rate ns=%" PRId64 " mode=%u hz=%" PRIu64 " documented=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),mode,hz,(unsigned)documented,*n);
    }
    return hz;''')
edit(r'''    if(!held&&!(v&1)&&divider_changed)advance_clock(s);
    if(!held&&(v&1))pmb7850_oak_reset(s);''',r'''    bool retime=false;
    if(!held&&!(v&1)&&divider_changed){
        uint16_t clk=0;
        if(g_strcmp0(g_getenv("EGOLD_DSP_PLL_DOCUMENTED"),"1")==0&&
            real_mcu_transfer(s,0xefd0,3,&clk)&&(clk&3)==3)retime=true;
        if(retime)pmb7850_oak_cgu_before(s);else advance_clock(s);
    }
    if(!held&&(v&1))pmb7850_oak_reset(s);''')
edit(r'''    }else if(!held&&!(v&1)&&divider_changed)pmb7850_oak_run(s);''',r'''    }else if(!held&&!(v&1)&&divider_changed){
        if(retime)pmb7850_oak_cgu_after(s);
        pmb7850_oak_run(s);
    }''')
p.write_text(s)
