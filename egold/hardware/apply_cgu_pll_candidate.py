#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional 52 MHz MCU PLL candidate. No extrapolation of undocumented
PLL lock or peripheral source selection. Physical PLL-off behavior stays
unchanged; nominal 52 MHz MCU is specified in Infineon PMB7850 product brief."""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/cgu/cgu.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit("    uint16_t mod_clk;","    uint16_t mod_clk;\n    bool pll52;")
edit("    clock_update(p->osc, period);\n    clock_update(p->core, core_divider ? period * 2 : period);",
"""    clock_update(p->osc, period);
    /* CORE_CLK bit0 enables PLL (measured C60 register definition).
     * Its selection of MCU 52 MHz remains an experiment, not a measured
     * physical clock relation. Peripheral clocks remain oscillator-based. */
    bool pll=(p->core_clk & 1)!=0;
    uint64_t core_period=(pll&&p->pll52)?CLOCK_PERIOD_FROM_HZ(52000000):period;
    clock_update(p->core, core_divider ? core_period * 2 : core_period);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-cgu: ns=%" PRId64 " pll=%u dsp_pll=%u divider=%u core_hz=%u\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),pll,(p->core_clk&2)!=0,
        core_divider>1?2:core_divider,
        (pll&&p->pll52?52000000:p->xtal)/(core_divider?2:1));""")
edit('    DEFINE_PROP_UINT32("xtal", Pmb7850Cgu, xtal, 26000000),',
     '    DEFINE_PROP_UINT32("xtal", Pmb7850Cgu, xtal, 26000000),\n    DEFINE_PROP_BOOL("egold-pll-52",Pmb7850Cgu,pll52,false),')
p.write_text(s)
