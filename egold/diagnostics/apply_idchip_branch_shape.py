#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded IDCHIP-associated branch shape and immediate successor store classes.
This is observational, not a proven control-dependence graph. No values,
PCs, addresses, branch outcomes or instruction bytes leave the observer.
"""
import argparse
from pathlib import Path

def apply(root):
    p=root/"target/c166/op_helper.c";s=p.read_text()
    def once(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a))
        s=s.replace(a,b,1)
    once('''    unsigned op,left_kind,left_mem,right_kind,right_mem,left_ram_writer,left_ram_source,right_ram_writer,right_ram_source;
} LiteralAluInputs;''','''    unsigned op,left_kind,left_mem,right_kind,right_mem,left_ram_writer,left_ram_source,right_ram_writer,right_ram_source;
    unsigned left_idchip_alu,right_idchip_alu;
} LiteralAluInputs;''')
    once('''void HELPER(egold_literal_alu_inputs)(void *bank,uint32_t reg,uint32_t byte){''','''static unsigned literal_idchip_previous_alu(void *bank,unsigned reg){
    if(!bank||reg>=16||!literal_writers)return 0;
    LiteralWriter *w=g_hash_table_lookup(literal_writers,(uint8_t *)bank+2*reg);
    return w&&w->origin.root_valid&&
        (w->origin.root_memory==5||w->origin.root_ram_source==5)?w->origin.root_alu_op:0;
}
void HELPER(egold_literal_alu_inputs)(void *bank,uint32_t reg,uint32_t byte){''')
    once('''    else if(literal_alu_form==2)literal_input_kind(literal_source_bank,literal_alu_reg,
        &literal_inputs.right_kind,&literal_inputs.right_mem,&literal_inputs.right_ram_writer,&literal_inputs.right_ram_source);
}''','''    else if(literal_alu_form==2)literal_input_kind(literal_source_bank,literal_alu_reg,
        &literal_inputs.right_kind,&literal_inputs.right_mem,&literal_inputs.right_ram_writer,&literal_inputs.right_ram_source);
    if(reg<16)literal_inputs.left_idchip_alu=literal_idchip_previous_alu(bank,reg);
    if(literal_alu_form==2)literal_inputs.right_idchip_alu=literal_idchip_previous_alu(literal_source_bank,literal_alu_reg);
}''')
    once('''void HELPER(egold_literal_branch)(uint32_t taken){
    if(g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0 && literal_flag_seq){''','''static uint64_t idchip_follow_seq,idchip_follow_frame;
static unsigned idchip_follow_nesting,idchip_shape_count;
void HELPER(egold_literal_branch)(uint32_t taken){
    /* Any next observed conditional closes the preceding short window. */
    idchip_follow_seq=0;
    if(g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0 && literal_flag_seq){''')
    once('''        static uint32_t counts[ARRAY_SIZE(groups)];''','''        if(groups[0]||groups[1]||groups[2]){
            idchip_follow_seq=literal_seq;
            idchip_follow_frame=literal_branch_frame();
            idchip_follow_nesting=literal_nesting;
            if(idchip_shape_count<8){
                ++idchip_shape_count;
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-idchip-shape ns=%" PRId64 " op=%u left=%u right=%u la=%u ra=%u gap=%u\\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),literal_flag_inputs.op,
                    literal_flag_inputs.left_kind,literal_flag_inputs.right_kind,
                    literal_flag_inputs.left_idchip_alu,literal_flag_inputs.right_idchip_alu,
                    (unsigned)MIN(literal_seq-literal_flag_seq,UINT64_C(64)));
            }
        }
        static uint32_t counts[ARRAY_SIZE(groups)];''')
    once('''void HELPER(egold_literal_ram_store)(uint32_t addr,uint32_t width){
    unsigned writer=3,source=0;''','''void HELPER(egold_literal_ram_store)(uint32_t addr,uint32_t width){
    bool follow=idchip_follow_seq&&literal_seq>idchip_follow_seq&&
        literal_seq-idchip_follow_seq<=16&&literal_nesting==idchip_follow_nesting&&
        literal_branch_frame()==idchip_follow_frame;
    unsigned writer=3,source=0;''')
    once('''        if(mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr))literal_ram_note(mr,xlat,writer,source);''','''        if(n==0&&follow){
            unsigned group=!mr?3:g_str_has_prefix(memory_region_name(mr),"cfi-flash[")?1:
                memory_region_is_ram(mr)?0:2;
            static uint32_t counts[4];
            if(counts[group]<UINT32_MAX)++counts[group];
            uint32_t count=counts[group];
            if((count&(count-1))==0)
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-idchip-follow-store ns=%" PRId64 " group=%u count=%u\\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,count);
        }
        if(mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr))literal_ram_note(mr,xlat,writer,source);''')
    p.write_text(s)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("qemu",type=Path);a=ap.parse_args();apply(a.qemu)
