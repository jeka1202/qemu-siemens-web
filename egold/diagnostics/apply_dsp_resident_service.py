#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Identify executed public resident ROM service families, never guest values.

The hash-verified 1203 disassembly shows a resident shared-word-3
dispatcher with its call table in data ROM. Classify the actual executed
call target against that public table into deliberately coarse families.
No guest command number, address, data, return value, branch outcome
or altered behavior is emitted. In particular separate the explicit
unavailable stub family from implemented public handlers.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"hw/ifx16/mailbox/pmb7850_oak_bridge.c"
s=p.read_text()
a="void pmb7850_oak_run(Pmb7850OakBridge *s)\n{"
b=r'''
static bool service_class_enabled(void){
    return g_strcmp0(g_getenv("EGOLD_DSP_SERVICE_CLASS"),"1")==0;
}
/* Static public 1203 table, not derived from handset traffic. */
static unsigned public_service_class(PMB7850DSP *d){
    if(!d->drom)return 0;
    for(unsigned i=1;i<=45;i++){
        if(d->cpu.pc!=d->drom[0x5bcf+i-0x4000])continue;
        if(i<=2)return 1; /* bounded internal configuration */
        if(i==3)return 2; /* modulator parameter configuration */
        if(i==4)return 3; /* parameter-block copy */
        if(i<=7)return 4; /* explicit zero-result stubs */
        if(i==8)return 5; /* reset / reinitialize */
        if(i<=35)return 6; /* other resident handlers */
        return 7; /* program RAM extension vector */
    }
    return 0;
}
static void public_service_class_count(unsigned c){
    static uint32_t counts[8];
    uint32_t *n=&counts[c];
    if(*n!=UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-public-service ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),c,*n);
}
'''+a
assert s.count(a)==1
s=s.replace(a,b,1)
a="            OakResult r=pmb7850_dsp_step(s->real);"
b="""            bool service_call=service_class_enabled()&&s->real->cpu.pc==0x181e;
            uint64_t before=s->real->instructions;
            OakResult r=pmb7850_dsp_step(s->real);
            if(service_call&&r==OAK_OK&&s->real->instructions!=before)
                public_service_class_count(public_service_class(s->real));"""
assert s.count(a)==1
s=s.replace(a,b,1)
p.write_text(s)
