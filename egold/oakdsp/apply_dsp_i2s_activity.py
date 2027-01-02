#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Passive I2S activity categories, no samples, control words or behavior changes."""
from pathlib import Path
import sys
base=Path(sys.argv[1])/"hw/ifx16/mailbox"
def edit(name,a,b):
    p=base/name;s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
h="pmb7850_dsp.h";c="pmb7850_dsp.c";b="pmb7850_oak_bridge.c"
edit(h,"    uint16_t i2s_samples[2][32];uint8_t i2s_wr[2],i2s_rd[2];",
     "    uint16_t i2s_samples[2][32];uint8_t i2s_wr[2],i2s_rd[2];\n    void (*i2s_observe)(void *,unsigned);\n    void *i2s_observe_opaque;")
edit(c,"static bool peripheral_read(PMB7850DSP *s,uint16_t a,uint16_t *v) {",r'''static void observe_i2s(PMB7850DSP *s,unsigned event){
    if(s->i2s_observe)s->i2s_observe(s->i2s_observe_opaque,event);
}
static bool peripheral_read(PMB7850DSP *s,uint16_t a,uint16_t *v) {
    if(a>=0xe560&&a<=0xe562)observe_i2s(s,4);''')
edit(c,"        unsigned n=a-0xe560;s->i2s_samples[n][s->i2s_wr[n]]=v;",
     "        unsigned n=a-0xe560;observe_i2s(s,n+2);s->i2s_samples[n][s->i2s_wr[n]]=v;")
edit(c,"    } else if(a==0xe562)s->i2s_ctrl=v&0xfff;",r'''    } else if(a==0xe562){
        s->i2s_ctrl=v&0xfff;
        observe_i2s(s,(s->i2s_ctrl&3)==3?1:0);
    }''')
edit(c,"            while(ticks--){\n                for(unsigned n=0;n<2;n++)s->i2s_rd[n]=(s->i2s_rd[n]+1)&31;",
     "            while(ticks--){\n                observe_i2s(s,5);\n                for(unsigned n=0;n<2;n++)s->i2s_rd[n]=(s->i2s_rd[n]+1)&31;")
edit(c,"                   ((s->i2s_wr[1]-s->i2s_rd[1])&31)==level)s->irq_flags[0]|=0x4000;",
     "                   ((s->i2s_wr[1]-s->i2s_rd[1])&31)==level){s->irq_flags[0]|=0x4000;observe_i2s(s,6);}")
edit(b,"bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)",r'''static void observe_i2s_activity(void *opaque,unsigned event){
    (void)opaque;
    static uint32_t counts[7];
    uint32_t *n=&counts[event];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-i2s-activity ns=%" PRId64 " event=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,*n);
}
bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)''')
edit(b,"        pmb7850_dsp_init(s->real,s->program,s->initial_data,0xa030,real_shared_read,real_shared_write,s);",r'''        pmb7850_dsp_init(s->real,s->program,s->initial_data,0xa030,real_shared_read,real_shared_write,s);
        if(g_strcmp0(g_getenv("EGOLD_DSP_I2S_OBSERVE"),"1")==0){
            s->real->i2s_observe=observe_i2s_activity;
            s->real->i2s_observe_opaque=s;
        }''')
