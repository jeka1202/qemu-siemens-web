#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify direct MCU conditions derived from marked real DSP words.

The public 1203 ROM interface has command classes PLOAD/DLOAD/BRANCH/
PREAD/DREAD (0..4). Record only the last observed immutable-ROM read of
the command field, not an assumed dispatch or arbitrary command value.
Associate marked response words with header/transfer-data category and
actual direct flag-producer/condition form. No values, PC, addresses,
branch outcome, data, guessed response or forced behavior.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
bridge="hw/ifx16/mailbox/"
edit(bridge+"pmb7850_oak_bridge.h","void egold_dsp_response_overwrite(MemoryRegion *,hwaddr);",
     "void egold_dsp_response_overwrite(MemoryRegion *,hwaddr);\nunsigned egold_dsp_response_last_meta(void);\nvoid egold_dsp_response_command_reset(MemoryRegion *,hwaddr);")
edit(bridge+"pmb7850_oak_bridge.c","static uint8_t response_marks[SHARED_WORDS],response_seen[SHARED_WORDS];",r'''
static uint8_t response_marks[SHARED_WORDS],response_seen[SHARED_WORDS];
static uint8_t response_meta[SHARED_WORDS],response_command,response_last_meta;
unsigned egold_dsp_response_last_meta(void){return response_last_meta;}
void egold_dsp_response_command_reset(MemoryRegion *mr,hwaddr off){
    if(mr==response_region&&!off)response_command=0;
}''')
edit(bridge+"pmb7850_oak_bridge.c","    unsigned slot=off/2,kind=response_marks[slot];",
     "    unsigned slot=off/2,kind=response_marks[slot];\n    response_last_meta=response_meta[slot];")
edit(bridge+"pmb7850_oak_bridge.c","    response_marks[slot]=response_seen[slot]=0;",
     "    response_marks[slot]=response_seen[slot]=response_meta[slot]=0;")
edit(bridge+"pmb7850_oak_bridge.c","    response_marks[offset]=kind;response_seen[offset]=0;",
     "    response_marks[offset]=kind;response_seen[offset]=0;\n    response_meta[offset]=response_command|((offset<3?1:2)<<4);")
edit(bridge+"pmb7850_oak_bridge.c","    *v=pmb7850_oak_shared_read(opaque,offset);return true;",r'''
    Pmb7850OakBridge *s=opaque;
    *v=pmb7850_oak_shared_read(s,offset);
    if(response_path_enabled()&&s->real&&s->startup_reported&&
       s->real->cpu.pc>=PMB7850_PRAM_WORDS&&offset==0){
        response_region=s->shared;
        response_command=*v<=4?*v+1:6;
    }
    return true;''')
edit(bridge+"pmb7850_oak_bridge.c","        memset(response_marks,0,sizeof(response_marks));memset(response_seen,0,sizeof(response_seen));response_region=NULL;",
     """        memset(response_marks,0,sizeof(response_marks));memset(response_seen,0,sizeof(response_seen));
        memset(response_meta,0,sizeof(response_meta));response_command=response_last_meta=0;response_region=NULL;""")
edit("hw/ifx16/soc/soc.c","    egold_dsp_response_overwrite(ram,word_offset);",
     "    egold_dsp_response_overwrite(ram,word_offset);\n    egold_dsp_response_command_reset(ram,word_offset);")
edit("target/c166/op_helper.c","static bool reply_kind(unsigned k){return k>=9&&k<=11;}",r'''
static bool reply_kind(unsigned k){return k>=9&&k<=11;}
static void response_direct_class(unsigned meta,unsigned form,unsigned condition){
    /* command 0=not observed; 6=other; 7=mixed; slot 1=header,2=data,3=mixed. */
    unsigned command=meta&15,slot=(meta>>4)&3;
    if(command>7||!slot)return;
    form=MIN(form,15);condition=MIN(condition,31);
    static uint32_t counts[8][4][16][32];
    uint32_t *n=&counts[command][slot][form][condition];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-response-direct ns=%" PRId64 " command=%u slot=%u form=%u condition=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),command,slot,form,condition,*n);
}''')
# Globals must precede all flag-helper and per-instruction reset definitions.
edit("target/c166/op_helper.c","static bool literal_branch_reported;",
     "static bool literal_branch_reported;\nstatic unsigned response_current_meta,response_flag_meta;")
edit("target/c166/op_helper.c","static void literal_branch_reset(void){",
     "static void literal_branch_reset(void){response_current_meta=0;")
edit("target/c166/op_helper.c","void HELPER(egold_literal_flags)(uint32_t mask){",
     "void HELPER(egold_literal_flags)(uint32_t mask){\n    response_flag_meta=response_current_meta;")
edit("target/c166/op_helper.c","unsigned egold_dsp_response_alias_origin(unsigned);",
     "unsigned egold_dsp_response_alias_origin(unsigned);\nunsigned egold_dsp_response_last_meta(void);")
edit("target/c166/op_helper.c","        if(reply)kind=reply;",r'''        if(reply){
            kind=reply;
            unsigned meta=egold_dsp_response_last_meta();
            if(!response_current_meta)response_current_meta=meta;
            else if(response_current_meta!=meta)response_current_meta=0x37;
        }''')
edit("target/c166/op_helper.c","    bool direct=reply_kind(literal_flag_mem);",
     "    bool direct=reply_kind(literal_flag_mem);\n    if(direct&&response_flag_meta)response_direct_class(response_flag_meta,literal_flag_class,literal_code);")
