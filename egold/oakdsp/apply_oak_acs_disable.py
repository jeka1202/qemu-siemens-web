#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measured disabled ACS: writes/steps keep state (egold-dev 1fbfd7e6).
Keep the enabled algorithm and legacy default; observe only public event
categories, not any operands/results. No DSP command or firmware bypass.
"""
from pathlib import Path
import sys
base=Path(sys.argv[1])/"hw/ifx16/mailbox"
def edit(name,a,b):
    p=base/name;s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
h="pmb7850_dsp.h";c="pmb7850_dsp.c";b="pmb7850_oak_bridge.c"
edit(h,"    uint16_t acs_ctrl,acs_in[4],acs_out[2],acs_metric_b,acs_path[2];",
     "    uint16_t acs_ctrl,acs_in[4],acs_out[2],acs_metric_b,acs_path[2];\n    bool measured_acs_disable;\n    void (*acs_disable_observe)(void *,unsigned);\n    void *acs_disable_opaque;")
edit(c,"    if(port>3)return false;\n    s->acs_in[port]=v;",r'''    if(port>3)return false;
    if(!(s->acs_ctrl&1)){
        if(s->acs_disable_observe)s->acs_disable_observe(s->acs_disable_opaque,1);
        if(s->measured_acs_disable)return true;
    }
    s->acs_in[port]=v;''')
edit(c,"    if(!(s->acs_ctrl&1))return false;\n    uint16_t a0=",r'''    if(!(s->acs_ctrl&1)){
        if(s->acs_disable_observe)s->acs_disable_observe(s->acs_disable_opaque,2);
        if(!s->measured_acs_disable)return false;
    }
    uint16_t a0=''')
edit(c,"    *v=acs_max(a1,b1);\n    if(s->acs_ctrl&2){",
     "    *v=acs_max(a1,b1);\n    if(!(s->acs_ctrl&1))return true;\n    if(s->acs_ctrl&2){")
edit(c,"static bool peripheral_write(PMB7850DSP *s,uint16_t a,uint16_t v) {\n",r'''static bool peripheral_write(PMB7850DSP *s,uint16_t a,uint16_t v) {
    if(!(s->acs_ctrl&1)&&((a>=0xe541&&a<=0xe544)||(a>=0xe548&&a<=0xe54c))){
        if(s->acs_disable_observe)s->acs_disable_observe(s->acs_disable_opaque,0);
        if(s->measured_acs_disable)return true;
    }
''')
edit(b,"bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)",r'''static void observe_acs_disable(void *opaque,unsigned event){
    Pmb7850OakBridge *s=opaque;
    bool enabled=s->real->measured_acs_disable;
    static uint32_t counts[2][3];
    uint32_t *n=&counts[enabled][event];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-acs-disable ns=%" PRId64 " event=%u measured=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,(unsigned)enabled,*n);
}
bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)''')
edit(b,"        pmb7850_dsp_init(s->real,s->program,s->initial_data,0xa030,real_shared_read,real_shared_write,s);",r'''        pmb7850_dsp_init(s->real,s->program,s->initial_data,0xa030,real_shared_read,real_shared_write,s);
        s->real->measured_acs_disable=g_strcmp0(g_getenv("EGOLD_DSP_MEASURED_ACS_DISABLE"),"1")==0;
        if(s->real->measured_acs_disable||g_strcmp0(g_getenv("EGOLD_DSP_ACS_DISABLE_OBSERVE"),"1")==0){
            s->real->acs_disable_observe=observe_acs_disable;
            s->real->acs_disable_opaque=s;
        }''')
