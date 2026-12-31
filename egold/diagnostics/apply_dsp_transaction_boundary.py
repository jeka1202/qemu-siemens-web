#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe shared-data consumers relative to physical CFS0/pulse/clear.

Public physical PMB7850 fixture unit/dsp/dsp-hw.c defines a host set,
host pulse, DSP-side clear, then transfer read. Pair only strict observed
boundaries, not assumed command dispatch. Aggregate bounded distinct
consumer sites and transaction generations without exposing addresses,
branch outcomes, firmware payloads or generation identifiers.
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
edit(base+"pmb7850_dsp.h","    uint16_t flags, irq_flags[3], irq_enable[3], debug;",
     """    uint16_t flags, irq_flags[3], irq_enable[3], debug;
    uint32_t observed_tx_serial, observed_tx_active, observed_tx_completed;
    bool observed_tx_armed;""")
edit(base+"pmb7850_dsp.c","    else if(a==0xe59b)s->flags&=~v;",
     """    else if(a==0xe59b){
        if((v&1)&&(s->flags&1)){
            s->observed_tx_completed=s->observed_tx_active;
            s->observed_tx_active=0;s->observed_tx_armed=false;
        }
        s->flags&=~v;
    }""")
edit(base+"pmb7850_dsp.c","    s->flags=0;s->debug=0;s->tomcu=0;s->stopped=false;",
     """    s->flags=0;s->debug=0;s->tomcu=0;s->stopped=false;
    s->observed_tx_active=s->observed_tx_completed=0;s->observed_tx_armed=false;""")
edit(base+"pmb7850_dsp.c","void pmb7850_dsp_mcu_set_flags(PMB7850DSP *s,uint16_t v){s->flags|=v;}",
     """void pmb7850_dsp_mcu_set_flags(PMB7850DSP *s,uint16_t v){
    if((v&1)&&!(s->flags&1))s->observed_tx_armed=true;
    s->flags|=v;
}""")
edit(base+"pmb7850_dsp.c","void pmb7850_dsp_mcu_clear_flags(PMB7850DSP *s,uint16_t v){s->flags&=~v;}",
     """void pmb7850_dsp_mcu_clear_flags(PMB7850DSP *s,uint16_t v){
    if((v&1)&&(s->flags&1)){s->observed_tx_active=0;s->observed_tx_armed=false;}
    s->flags&=~v;
}""")
edit(base+"pmb7850_dsp.c","void pmb7850_dsp_mcu_pulse(PMB7850DSP *s,unsigned line) {",
     """void pmb7850_dsp_mcu_pulse(PMB7850DSP *s,unsigned line) {
    if(line==0){
        if(s->observed_tx_armed&&(s->flags&1)){
            if(s->observed_tx_serial!=UINT32_MAX)
                s->observed_tx_active=++s->observed_tx_serial;
            s->observed_tx_armed=false;
        }else if(s->observed_tx_active){
            /* Multiple pulse before clear: not a strict paired boundary. */
            s->observed_tx_active=0;
        }
    }""")
edit(base+"pmb7850_oak_bridge.h","unsigned egold_dsp_response_last_meta(void);",
     """unsigned egold_dsp_response_last_meta(void);
uint32_t egold_dsp_response_last_tx(void);
unsigned egold_dsp_response_last_phase(void);""")
edit(base+"pmb7850_oak_bridge.c","static uint8_t response_meta[SHARED_WORDS],response_command,response_last_meta;",
     """static uint8_t response_meta[SHARED_WORDS],response_command,response_last_meta;
static uint32_t response_tx_slot[SHARED_WORDS],response_tx_last;
static unsigned response_tx_phase;
static PMB7850DSP *response_tx_dsp;
uint32_t egold_dsp_response_last_tx(void){return response_tx_last;}
unsigned egold_dsp_response_last_phase(void){return response_tx_phase;}""")
edit(base+"pmb7850_oak_bridge.c","    response_last_meta=response_meta[slot];",
     """    response_last_meta=response_meta[slot];
    response_tx_last=response_tx_slot[slot];response_tx_phase=0;
    if(response_tx_last&&response_tx_dsp){
        if(response_tx_last==response_tx_dsp->observed_tx_active)response_tx_phase=1;
        else if(response_tx_last==response_tx_dsp->observed_tx_completed)response_tx_phase=2;
    }
    if(!response_tx_phase)response_tx_last=0;""")
edit(base+"pmb7850_oak_bridge.c","    response_marks[slot]=response_seen[slot]=response_meta[slot]=0;",
     """    response_marks[slot]=response_seen[slot]=response_meta[slot]=0;
    response_tx_slot[slot]=0;""")
edit(base+"pmb7850_oak_bridge.c","    response_meta[offset]=response_command|((offset<3?1:2)<<4);",
     """    response_meta[offset]=response_command|((offset<3?1:2)<<4);
    response_tx_dsp=s->real;response_tx_slot[offset]=s->real->observed_tx_active;""")
edit(base+"pmb7850_oak_bridge.c","        memset(response_meta,0,sizeof(response_meta));response_command=response_last_meta=0;response_region=NULL;",
     """        memset(response_meta,0,sizeof(response_meta));response_command=response_last_meta=0;response_region=NULL;
        memset(response_tx_slot,0,sizeof(response_tx_slot));response_tx_dsp=NULL;
        response_tx_last=response_tx_phase=0;""")
cpu="target/c166/op_helper.c"
edit(cpu,"static unsigned response_current_meta,response_flag_meta;",
     """static unsigned response_current_meta,response_flag_meta;
static uint32_t response_current_tx,response_flag_tx;
static unsigned response_current_phase,response_flag_phase;
static bool response_current_tx_seen;""")
edit(cpu,"static void literal_branch_reset(void){response_current_meta=0;",
     """static void literal_branch_reset(void){response_current_meta=0;
    response_current_tx=response_current_phase=0;response_current_tx_seen=false;""")
edit(cpu,"    response_flag_meta=response_current_meta;",
     """    response_flag_meta=response_current_meta;
    response_flag_tx=response_current_tx;response_flag_phase=response_current_phase;""")
edit(cpu,"unsigned egold_dsp_response_last_meta(void);",
     """unsigned egold_dsp_response_last_meta(void);
uint32_t egold_dsp_response_last_tx(void);
unsigned egold_dsp_response_last_phase(void);""")
edit(cpu,"            unsigned meta=egold_dsp_response_last_meta();",
     """            unsigned meta=egold_dsp_response_last_meta();
            uint32_t tx=egold_dsp_response_last_tx();
            unsigned phase=egold_dsp_response_last_phase();
            if(!response_current_tx_seen){
                response_current_tx_seen=true;response_current_tx=tx;response_current_phase=phase;
            }else if(response_current_tx!=tx||response_current_phase!=phase){
                response_current_tx=response_current_phase=0;
            }""")
edit(cpu,"static bool reply_kind(unsigned k){return k>=9&&k<=11;}",r'''
static bool reply_kind(unsigned k){return k>=9&&k<=11;}
/* Keys never leave the process; bounded exact unique counts. */
static void response_transaction_consumer(void){
    unsigned p=MIN(response_flag_phase,2);
    static struct {uint32_t execution,sites[64],tx[64];unsigned ns,nt;bool capped;} rows[3];
    unsigned i;
    bool new_key=false;
    if(rows[p].execution!=UINT32_MAX)rows[p].execution++;
    for(i=0;i<rows[p].ns;i++)if(rows[p].sites[i]==literal_current_pc)break;
    if(i==rows[p].ns){
        if(i<64){rows[p].sites[rows[p].ns++]=literal_current_pc;new_key=true;}
        else rows[p].capped=true;
    }
    if(response_flag_tx&&p){
        for(i=0;i<rows[p].nt;i++)if(rows[p].tx[i]==response_flag_tx)break;
        if(i==rows[p].nt){
            if(i<64){rows[p].tx[rows[p].nt++]=response_flag_tx;new_key=true;}
            else rows[p].capped=true;
        }
    }
    uint32_t n=rows[p].execution;
    if(new_key||(n&&(n&(n-1))==0))qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-tx-boundary ns=%" PRId64 " phase=%u executions=%u sites=%u transactions=%u capped=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),p,n,rows[p].ns,rows[p].nt,(unsigned)rows[p].capped);
}''')
edit(cpu,"    if(direct&&response_flag_meta)response_direct_class(response_flag_meta,literal_flag_class,literal_code);",
     """    if(direct&&response_flag_meta){
        response_direct_class(response_flag_meta,literal_flag_class,literal_code);
        if(g_strcmp0(g_getenv("EGOLD_DSP_TX_BOUNDARY"),"1")==0)response_transaction_consumer();
    }""")
