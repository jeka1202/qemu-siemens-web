#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe later real DSP shared-buffer word origins, never payload or addresses.

Mark writes after authentic startup, distinguishing immutable program ROM
and guest-loaded program RAM. Overwrites clear actual backing-word marks.
Conservative existing MCU MOV/ALU/RAM lineage reports conditional ancestry,
not proof of an error predicate. No changes to the model or firmware.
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
edit(bridge+"pmb7850_oak_bridge.h",
     "void egold_dsp_startup_overwrite(MemoryRegion *,hwaddr);",
     "void egold_dsp_startup_overwrite(MemoryRegion *,hwaddr);\nunsigned egold_dsp_response_origin(MemoryRegion *,hwaddr);\nunsigned egold_dsp_response_alias_origin(unsigned);\nvoid egold_dsp_response_overwrite(MemoryRegion *,hwaddr);")
edit(bridge+"pmb7850_oak_bridge.c","static MemoryRegion *startup_region;",r'''
static MemoryRegion *response_region;
static uint8_t response_marks[SHARED_WORDS],response_seen[SHARED_WORDS];
static bool response_path_enabled(void){
    return g_strcmp0(g_getenv("EGOLD_DSP_RESPONSE_PATH"),"1")==0;
}
static void response_count(unsigned cat){
    static uint32_t counts[7];
    uint32_t *n=&counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-response-path ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
unsigned egold_dsp_response_origin(MemoryRegion *mr,hwaddr off){
    if(!response_path_enabled()||!response_region||mr!=response_region||off>=SHARED_WORDS*2)return 0;
    unsigned slot=off/2,kind=response_marks[slot];
    if(kind==9||kind==10){
        response_count(kind==9?2:3);
        if(!response_seen[slot]){response_seen[slot]=1;response_count(kind==9?4:5);}
    }
    return kind;
}
/* E806 is mapped through the native mailbox and reads shared word 3.
 * The observed CPU read must still verify the actual mailbox owner. */
unsigned egold_dsp_response_alias_origin(unsigned lane){
    return lane<2?egold_dsp_response_origin(response_region,6+lane):0;
}
void egold_dsp_response_overwrite(MemoryRegion *mr,hwaddr off){
    if(!response_region||mr!=response_region||off>=SHARED_WORDS*2)return;
    unsigned slot=off/2;
    if(response_marks[slot])response_count(6);
    response_marks[slot]=response_seen[slot]=0;
}
static void response_mark(Pmb7850OakBridge *s,uint16_t offset){
    if(!response_path_enabled()||!s->real||!s->shared||!s->startup_reported||offset>=SHARED_WORDS)return;
    response_region=s->shared;
    unsigned kind=s->real->cpu.pc<PMB7850_PRAM_WORDS?10:9;
    response_marks[offset]=kind;response_seen[offset]=0;
    response_count(kind==9?0:1);
}
static MemoryRegion *startup_region;''')
edit(bridge+"pmb7850_oak_bridge.c","    egold_dsp_startup_overwrite(s->shared,offset*2);",
     "    egold_dsp_startup_overwrite(s->shared,offset*2);\n    egold_dsp_response_overwrite(s->shared,offset*2);")
edit(bridge+"pmb7850_oak_bridge.c",'''        startup_path_count(2+offset);
    }
    return true;''','''        startup_path_count(2+offset);
    }
    response_mark(s,offset);
    return true;''')
edit(bridge+"pmb7850_oak_bridge.c","    if(s->shared==startup_region){memset(startup_marks,0,sizeof(startup_marks));startup_region=NULL;}",
     """    if(s->shared==startup_region){memset(startup_marks,0,sizeof(startup_marks));startup_region=NULL;}
    if(s->shared==response_region){
        memset(response_marks,0,sizeof(response_marks));memset(response_seen,0,sizeof(response_seen));response_region=NULL;
    }""")
edit("hw/ifx16/soc/soc.c","    egold_dsp_startup_overwrite(ram,word_offset);",
     "    egold_dsp_startup_overwrite(ram,word_offset);\n    egold_dsp_response_overwrite(ram,word_offset);")
edit("target/c166/op_helper.c","unsigned egold_dsp_startup_origin(MemoryRegion *,hwaddr);",
     "unsigned egold_dsp_startup_origin(MemoryRegion *,hwaddr);\nunsigned egold_dsp_response_origin(MemoryRegion *,hwaddr);\nunsigned egold_dsp_response_alias_origin(unsigned);")
edit("target/c166/op_helper.c","    if(a>=6&&a<=8&&b>=6&&b<=8)return a==b?a:8;",
     """    if(a>=9&&a<=11&&b>=9&&b<=11)return a==b?a:11;
    if(a>=9&&a<=11)return a;
    if(b>=9&&b<=11)return b;
    if(a>=6&&a<=8&&b>=6&&b<=8)return a==b?a:8;""")
edit("target/c166/op_helper.c","        if(startup)kind=startup;",
     """        if(startup)kind=startup;
        unsigned reply=egold_dsp_response_origin(mr,xlat);
        uint32_t phys=(addr+n)&C166_ADDR_MASK;
        if(!reply&&mr&&phys>=0xe806&&phys<0xe808&&
           memory_region_owner(mr)&&
           g_strcmp0(object_get_typename(memory_region_owner(mr)),"pmb7850-mailbox")==0)
            reply=egold_dsp_response_alias_origin(phys&1);
        if(reply)kind=reply;""")
edit("target/c166/op_helper.c","void HELPER(egold_literal_branch)(uint32_t taken){",r'''
static bool reply_kind(unsigned k){return k>=9&&k<=11;}
static void response_dependency_observe(void){
    if(g_strcmp0(g_getenv("EGOLD_DSP_RESPONSE_PATH"),"1")!=0||!literal_flag_seq)return;
    bool direct=reply_kind(literal_flag_mem);
    bool reg=reply_kind(literal_flag_inputs.left_mem)||reply_kind(literal_flag_inputs.right_mem);
    bool ram=reply_kind(literal_flag_inputs.left_ram_source)||reply_kind(literal_flag_inputs.right_ram_source);
    bool cmp=(direct||reg||ram)&&literal_flag_inputs.op==8;
    bool imm=cmp&&(literal_flag_inputs.left_kind==1||literal_flag_inputs.right_kind==1);
    bool rom=literal_flag_mem==9||literal_flag_inputs.left_mem==9||literal_flag_inputs.right_mem==9||
        literal_flag_inputs.left_ram_source==9||literal_flag_inputs.right_ram_source==9;
    bool pram=literal_flag_mem==10||literal_flag_inputs.left_mem==10||literal_flag_inputs.right_mem==10||
        literal_flag_inputs.left_ram_source==10||literal_flag_inputs.right_ram_source==10;
    bool groups[]={direct,reg,ram,cmp,imm,rom,pram};
    static uint32_t counts[7];
    for(unsigned i=0;i<ARRAY_SIZE(groups);i++)if(groups[i]){
        uint32_t *n=&counts[i];if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-response-path ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),7+i,*n);
    }
}
void HELPER(egold_literal_branch)(uint32_t taken){
    response_dependency_observe();''')
