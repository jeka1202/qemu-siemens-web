#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Possible SCU chip-identification ancestry through observed word MOV/ALU/RAM.

This extends the existing bounded category tracker; it does not log values,
addresses, branches' targets or outcomes. It is not full taint analysis.
"""
import argparse
from pathlib import Path

def apply(root):
    p=root/"target/c166/op_helper.c";s=p.read_text()
    def once(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a))
        s=s.replace(a,b,1)
    once('''    if(!b||a==b)return a;
    return 4;
}''','''    if(!b||a==b)return a;
    /* 5 is the possible specific public IDCHIP origin. Preserve it
     * when a tracked source also depends on another mapped class. */
    if(a==5||b==5)return 5;
    return 4;
}''')
    once('''    if(kind>=3&&kind<=6){
        lineage.root_memory=literal_operand_memclass;''','''    if(kind>=3&&kind<=6){
        lineage.root_memory=literal_operand_memclass;''')
    once('''            memory_region_is_ram(mr)?2:3;
        if(!literal_memclass)literal_memclass=kind;
        else if(literal_memclass!=kind)literal_memclass=4;''','''            memory_region_is_ram(mr)?2:
            (g_strcmp0(memory_region_name(mr),"SCU.IDCHIP")==0 &&
             g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0)?5:3;
        literal_memclass=literal_merge_memory(literal_memclass,kind);''')
    once('''void HELPER(egold_literal_branch)(uint32_t taken){
    LiteralBranch *b=&literal_branches[literal_branch_count++%ARRAY_SIZE(literal_branches)];''','''void HELPER(egold_literal_branch)(uint32_t taken){
    if(g_strcmp0(g_getenv("EGOLD_IDCHIP_PATH"),"1")==0 && literal_flag_seq){
        bool groups[] = {
            literal_flag_mem==5,
            literal_flag_inputs.left_mem==5||literal_flag_inputs.right_mem==5,
            literal_flag_inputs.left_ram_source==5||literal_flag_inputs.right_ram_source==5,
        };
        static uint32_t counts[ARRAY_SIZE(groups)];
        for(unsigned i=0;i<ARRAY_SIZE(groups);i++)if(groups[i]){
            if(counts[i]<UINT32_MAX)++counts[i];
            uint32_t n=counts[i];
            if((n&(n-1))==0)
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-idchip-path ns=%" PRId64 " group=%u count=%u\\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),i,n);
        }
    }
    LiteralBranch *b=&literal_branches[literal_branch_count++%ARRAY_SIZE(literal_branches)];''')
    p.write_text(s)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("qemu",type=Path);a=ap.parse_args();apply(a.qemu)
