#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Track only actual public mask-ROM startup-word origins through MCU comparisons.
No fabricated identity, other shared payload, raw PC/address/operand, or forced
branch. Exact RAM backing marks clear on ordinary replicated-byte/word writes.
The category ancestry is conservative, not a complete dataflow or error proof.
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
     "void pmb7850_mailbox_set_shared(Object *,MemoryRegion *);",
     "void pmb7850_mailbox_set_shared(Object *,MemoryRegion *);\nunsigned egold_dsp_startup_origin(MemoryRegion *,hwaddr);\nvoid egold_dsp_startup_overwrite(MemoryRegion *,hwaddr);")
edit(bridge+"pmb7850_oak_bridge.c","uint16_t pmb7850_oak_shared_read(Pmb7850OakBridge *s,uint16_t offset)",r'''
static MemoryRegion *startup_region;
static uint8_t startup_marks[4];
static bool startup_path_enabled(void){
    return g_strcmp0(g_getenv("EGOLD_DSP_STARTUP_PATH"),"1")==0;
}
static void startup_path_count(unsigned cat){
    static uint32_t counts[12];
    uint32_t *n=&counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-dsp-startup-path ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
unsigned egold_dsp_startup_origin(MemoryRegion *mr,hwaddr off){
    if(!startup_path_enabled()||!startup_region||mr!=startup_region||off>=4)return 0;
    unsigned kind=startup_marks[off];
    if(kind==6||kind==7)startup_path_count(kind-6);
    return kind;
}
void egold_dsp_startup_overwrite(MemoryRegion *mr,hwaddr off){
    if(!startup_region||mr!=startup_region||off>=4)return;
    off&=~1u;
    if(startup_marks[off]||startup_marks[off+1])startup_path_count(4);
    startup_marks[off]=startup_marks[off+1]=0;
}
uint16_t pmb7850_oak_shared_read(Pmb7850OakBridge *s,uint16_t offset)''')
edit(bridge+"pmb7850_oak_bridge.c",
     """    stw_le_p((uint8_t *)memory_region_get_ram_ptr(s->shared)+offset*2,v);""",
     """    egold_dsp_startup_overwrite(s->shared,offset*2);
    stw_le_p((uint8_t *)memory_region_get_ram_ptr(s->shared)+offset*2,v);""")
edit(bridge+"pmb7850_oak_bridge.c",
     """    pmb7850_oak_shared_write(opaque,offset,v);return true;""",
     r'''    Pmb7850OakBridge *s=opaque;
    pmb7850_oak_shared_write(s,offset,v);
    /* Only authentic documented 1203 ROM's version/hardware startup values. */
    if(startup_path_enabled()&&s->real&&s->shared&&!s->startup_reported&&
       s->real->cpu.pc>=PMB7850_PRAM_WORDS&&
       ((offset==0&&v==0x1203)||(offset==1&&v==0xa030))){
        startup_region=s->shared;
        startup_marks[offset*2]=startup_marks[offset*2+1]=6+offset;
        startup_path_count(2+offset);
    }
    return true;''')
edit(bridge+"pmb7850_oak_bridge.c","void pmb7850_oak_reset(Pmb7850OakBridge *s)\n{",
     """void pmb7850_oak_reset(Pmb7850OakBridge *s)
{
    if(s->shared==startup_region){memset(startup_marks,0,sizeof(startup_marks));startup_region=NULL;}""")
edit("hw/ifx16/soc/soc.c","    hwaddr word_offset = offset & ~1;",
     "    hwaddr word_offset = offset & ~1;\n    egold_dsp_startup_overwrite(ram,word_offset);")
edit("target/c166/op_helper.c","static void literal_branch_memory(uint32_t addr,uint32_t width)",
     "unsigned egold_dsp_startup_origin(MemoryRegion *,hwaddr);\nstatic void literal_branch_memory(uint32_t addr,uint32_t width)")
edit("target/c166/op_helper.c","    if(a==5||b==5)return 5;",
     """    if(a>=6&&a<=8&&b>=6&&b<=8)return a==b?a:8;
    if(a>=6&&a<=8)return a;
    if(b>=6&&b<=8)return b;
    if(a==5||b==5)return 5;""")
edit("target/c166/op_helper.c",
     '''             g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0)?5:3;
        literal_memclass=literal_merge_memory(literal_memclass,kind);''',
     '''             g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0)?5:3;
        unsigned startup=egold_dsp_startup_origin(mr,xlat);
        if(startup)kind=startup;
        literal_memclass=literal_merge_memory(literal_memclass,kind);''')
edit("target/c166/op_helper.c","void HELPER(egold_literal_branch)(uint32_t taken){",r'''
static bool startup_kind(unsigned k){return k>=6&&k<=8;}
static void startup_dependency_observe(void){
    if(g_strcmp0(g_getenv("EGOLD_DSP_STARTUP_PATH"),"1")!=0||!literal_flag_seq)return;
    bool direct=startup_kind(literal_flag_mem);
    bool reg=startup_kind(literal_flag_inputs.left_mem)||startup_kind(literal_flag_inputs.right_mem);
    bool ram=startup_kind(literal_flag_inputs.left_ram_source)||startup_kind(literal_flag_inputs.right_ram_source);
    bool cmp=(direct||reg||ram)&&literal_flag_inputs.op==8;
    bool imm=cmp&&(literal_flag_inputs.left_kind==1||literal_flag_inputs.right_kind==1);
    bool versions=literal_flag_mem==6||literal_flag_inputs.left_mem==6||literal_flag_inputs.right_mem==6||
        literal_flag_inputs.left_ram_source==6||literal_flag_inputs.right_ram_source==6;
    bool silicon=literal_flag_mem==7||literal_flag_inputs.left_mem==7||literal_flag_inputs.right_mem==7||
        literal_flag_inputs.left_ram_source==7||literal_flag_inputs.right_ram_source==7;
    bool groups[]={direct,reg,ram,cmp,imm,versions,silicon};
    static uint32_t counts[7];
    for(unsigned i=0;i<ARRAY_SIZE(groups);i++)if(groups[i]){
        uint32_t *n=&counts[i];if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-dsp-startup-path ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),5+i,*n);
    }
}
void HELPER(egold_literal_branch)(uint32_t taken){
    startup_dependency_observe();''')
