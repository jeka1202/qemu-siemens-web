#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify actual shared-word roles around completed physical DSP exchanges.

The public physical C60 fixture writes fields 0..2 before a flag/pulse,
with data at word 3 and later. Record only fixed field groups actually
written by the MCU and read by immutable ROM before a marked DSP output,
not raw command/response content or inferred operation. No behavior change.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
base="hw/ifx16/mailbox/"
edit(base+"pmb7850_oak_bridge.h","unsigned egold_dsp_response_last_phase(void);",
     """unsigned egold_dsp_response_last_phase(void);
unsigned egold_dsp_response_last_fields(void);
void egold_dsp_transaction_host_write(MemoryRegion *,hwaddr);""")
edit(base+"pmb7850_oak_bridge.c","static PMB7850DSP *response_tx_dsp;",
     """static PMB7850DSP *response_tx_dsp;
static MemoryRegion *tx_fields_region;
static unsigned tx_fields_host_pending,tx_fields_host,tx_fields_rom,tx_fields_last;
static uint8_t tx_fields_slot[SHARED_WORDS];
static unsigned tx_field(unsigned slot){
    return slot==0?1:slot<3?2:slot==3?4:8;
}
unsigned egold_dsp_response_last_fields(void){return tx_fields_last;}
void egold_dsp_transaction_host_write(MemoryRegion *mr,hwaddr off){
    if(mr==tx_fields_region&&off<SHARED_WORDS*2)
        tx_fields_host_pending|=tx_field(off/2);
}""")
edit(base+"pmb7850_oak_bridge.c","    response_tx_last=response_tx_slot[slot];response_tx_phase=0;",
     """    response_tx_last=response_tx_slot[slot];response_tx_phase=0;
    tx_fields_last=tx_fields_slot[slot];""")
edit(base+"pmb7850_oak_bridge.c","    response_tx_slot[slot]=0;",
     """    response_tx_slot[slot]=0;tx_fields_slot[slot]=0;""")
edit(base+"pmb7850_oak_bridge.c","    response_tx_dsp=s->real;response_tx_slot[offset]=s->real->observed_tx_active;",
     """    response_tx_dsp=s->real;response_tx_slot[offset]=s->real->observed_tx_active;
    tx_fields_slot[offset]=s->real->observed_tx_active?tx_fields_host|(tx_fields_rom<<4):0;""")
edit(base+"pmb7850_oak_bridge.c","    *v=pmb7850_oak_shared_read(s,offset);",
     """    *v=pmb7850_oak_shared_read(s,offset);
    if(s->real&&s->real->observed_tx_active&&s->real->cpu.pc>=PMB7850_PRAM_WORDS)
        tx_fields_rom|=tx_field(offset);""")
edit(base+"pmb7850_oak_bridge.c","    if(!s->enabled)return;\n    if(s->real) {",
     """    if(!s->enabled)return;
    if(s->real) {
        tx_fields_host_pending=tx_fields_host=tx_fields_rom=tx_fields_last=0;
        memset(tx_fields_slot,0,sizeof(tx_fields_slot));""")
edit(base+"pmb7850_oak_bridge.c","        s->real=g_new0(PMB7850DSP,1);",
     """        s->real=g_new0(PMB7850DSP,1);
        tx_fields_region=s->shared;""")
edit(base+"pmb7850_oak_bridge.c","    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);",
     """    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);
    if(rising&1){
        tx_fields_host=s->real->observed_tx_active?tx_fields_host_pending:0;
        tx_fields_rom=0;tx_fields_host_pending=0;
    }""")
edit("hw/ifx16/soc/soc.c","    egold_dsp_response_command_reset(ram,word_offset);",
     """    egold_dsp_response_command_reset(ram,word_offset);
    egold_dsp_transaction_host_write(ram,word_offset);""")
cpu="target/c166/op_helper.c"
edit(cpu,"static bool response_current_tx_seen;",
     """static bool response_current_tx_seen;
static unsigned response_current_fields,response_flag_fields;""")
edit(cpu,"    response_current_tx=response_current_phase=0;response_current_tx_seen=false;",
     """    response_current_tx=response_current_phase=response_current_fields=0;response_current_tx_seen=false;""")
edit(cpu,"    response_flag_tx=response_current_tx;response_flag_phase=response_current_phase;",
     """    response_flag_tx=response_current_tx;response_flag_phase=response_current_phase;
    response_flag_fields=response_current_fields;""")
edit(cpu,"unsigned egold_dsp_response_last_phase(void);",
     """unsigned egold_dsp_response_last_phase(void);
unsigned egold_dsp_response_last_fields(void);""")
edit(cpu,"            unsigned phase=egold_dsp_response_last_phase();",
     """            unsigned phase=egold_dsp_response_last_phase(),fields=egold_dsp_response_last_fields();""")
edit(cpu,"                response_current_tx_seen=true;response_current_tx=tx;response_current_phase=phase;",
     """                response_current_tx_seen=true;response_current_tx=tx;response_current_phase=phase;response_current_fields=fields;""")
edit(cpu,"            }else if(response_current_tx!=tx||response_current_phase!=phase){",
     """            }else if(response_current_tx!=tx||response_current_phase!=phase||response_current_fields!=fields){""")
edit(cpu,"                response_current_tx=response_current_phase=0;",
     """                response_current_tx=response_current_phase=response_current_fields=0;""")
edit(cpu,"    unsigned p=MIN(response_flag_phase,2);",
     """    unsigned p=MIN(response_flag_phase,2);
    if(p==2&&response_flag_tx){
        unsigned host=response_flag_fields&15,rom=(response_flag_fields>>4)&15;
        static uint32_t counts[16][16];
        uint32_t *n=&counts[host][rom];
        if(*n!=UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-tx-fields ns=%" PRId64 " host=%u rom=%u executions=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),host,rom,*n);
    }""")
