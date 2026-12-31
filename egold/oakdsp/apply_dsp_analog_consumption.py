#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only analog-input consumption categories in the QEMU-only DSP copy.

Voice input E571 is separate from baseband RX buffer sampling. Mark a word
only when the existing disconnected-I/Q writer fills it; ordinary writes
clear the mark. Reset retains XRAM, so its marks are retained too. No sample
values, addresses, PC, ADC transfer function, or simulated RF responses.
"""
from pathlib import Path
import sys
base=Path(sys.argv[1])/"hw/ifx16/mailbox"
def edit(path,old,new):
    p=base/path
    s=p.read_text()
    assert s.count(old)==1,(path,old,s.count(old))
    p.write_text(s.replace(old,new,1))
edit("pmb7850_dsp.h","    uint32_t bb_phase;",r'''    uint32_t bb_phase;
    uint8_t analog_rx_mark[(PMB7850_XRAM_WORDS+7)/8];
    uint8_t analog_rx_read[(PMB7850_XRAM_WORDS+7)/8];
    uint32_t analog_counts[7];''')
edit("pmb7850_dsp.c",'#include "pmb7850_dsp.h"',r'''#include "qemu/osdep.h"
#include "qemu/log.h"
#include "qemu/timer.h"
#include "pmb7850_dsp.h"

static bool analog_observe_enabled(void){
    return g_strcmp0(g_getenv("EGOLD_DSP_ANALOG_OBSERVE"),"1")==0;
}
static void analog_observe(PMB7850DSP *s,unsigned cat){
    uint32_t *n=&s->analog_counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-analog ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
static bool analog_marked(const uint8_t *bits,uint16_t addr){
    return (bits[addr>>3]&(1u<<(addr&7)))!=0;
}
static void analog_mark(uint8_t *bits,uint16_t addr,bool set){
    uint8_t bit=1u<<(addr&7);
    if(set)bits[addr>>3]|=bit;
    else bits[addr>>3]&=~bit;
}
static void analog_rx_written(PMB7850DSP *s,uint16_t a){
    if(!analog_observe_enabled())return;
    analog_mark(s->analog_rx_mark,a,true);
    analog_mark(s->analog_rx_read,a,false);
    analog_observe(s,2);
}
static void analog_rx_read(PMB7850DSP *s,uint16_t a){
    if(!analog_observe_enabled()||!analog_marked(s->analog_rx_mark,a))return;
    analog_observe(s,3);
    if(!analog_marked(s->analog_rx_read,a)){
        analog_mark(s->analog_rx_read,a,true);
        analog_observe(s,4);
    }
}
static void analog_rx_overwrite(PMB7850DSP *s,uint16_t a){
    if(!analog_observe_enabled()||!analog_marked(s->analog_rx_mark,a))return;
    analog_observe(s,analog_marked(s->analog_rx_read,a)?6:5);
    analog_mark(s->analog_rx_mark,a,false);
    analog_mark(s->analog_rx_read,a,false);
}''')
edit("pmb7850_dsp.c","    else if(a>=0xe570&&a<0xe573)*v=s->afe_regs[a-0xe570];",r'''    else if(a>=0xe570&&a<0xe573){
        if(a==0xe571&&analog_observe_enabled())
            analog_observe(s,(s->clock_requests&1)&&!(s->afe_regs[2]&1)?0:1);
        *v=s->afe_regs[a-0xe570];
    }''')
edit("pmb7850_dsp.c","    if(a<PMB7850_XRAM_WORDS)*v=s->xram[a];",r'''    if(a<PMB7850_XRAM_WORDS){
        analog_rx_read(s,a);
        *v=s->xram[a];
    }''')
edit("pmb7850_dsp.c","    if(a<PMB7850_XRAM_WORDS)s->xram[a]=v;",r'''    if(a<PMB7850_XRAM_WORDS){
        analog_rx_overwrite(s,a);
        s->xram[a]=v;
    }''')
edit("pmb7850_dsp.c","                s->xram[p++]=0; /* explicitly disconnected analog input */",r'''                analog_rx_written(s,p);
                s->xram[p++]=0; /* explicitly disconnected analog input */''')
