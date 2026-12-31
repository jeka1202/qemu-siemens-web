#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare actual completed and error-bearing invocations of the same routine.

No raw PC, guest operands, instruction bytes, control targets, stack or
addresses exported. A matched conditional-prefix/opposite outcome is a
differential clue, not proof of causality. No forced path.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"target/c166/op_helper.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit("typedef struct {\n    uint32_t caller,target,ret,nesting;",r'''
#define LITERAL_DIFF_PREFIX 256u
#define LITERAL_DIFF_COMPLETED 1024u
typedef struct {
    uint32_t pc;
    uint8_t taken,mem_mask;
} LiteralDiffBranch;
typedef struct {
    uint32_t caller,target,ret,nesting;''')
edit("    bool candidate;\n} LiteralCall;",r'''    bool candidate;
    uint16_t diff_count;
    bool diff_truncated;
    LiteralDiffBranch diff[LITERAL_DIFF_PREFIX];
} LiteralCall;
static LiteralCall diff_completed[LITERAL_DIFF_COMPLETED];
static uint32_t diff_completed_count;
static bool diff_enabled(void){
    return g_strcmp0(g_getenv("EGOLD_LITERAL_INVOCATION_DIFF"),"1")==0;
}
static void diff_complete(const LiteralCall *f){
    if(!diff_enabled()||!f->diff_count)return;
    diff_completed[diff_completed_count++%LITERAL_DIFF_COMPLETED]=*f;
}''')
edit("static uint64_t literal_seq;",r'''static uint64_t literal_seq;
static void literal_invocation_compare(void){
    if(!diff_enabled())return;
    unsigned rank=0;
    unsigned available=MIN(diff_completed_count,LITERAL_DIFF_COMPLETED);
    for(int i=(int)literal_depth-1;i>=0&&rank<16;i--){
        const LiteralCall *f=&literal_calls[i];
        if(f->nesting!=literal_nesting)continue;
        rank++;
        unsigned same=0,diverged=0,best_len=0,best_mask=0,best_truncated=0;
        bool found=false;
        for(unsigned j=0;j<available;j++){
            const LiteralCall *old=&diff_completed[(diff_completed_count-1-j)%LITERAL_DIFF_COMPLETED];
            if(old->target!=f->target||old->nesting!=f->nesting)continue;
            same++;
            unsigned limit=MIN(old->diff_count,f->diff_count),k=0;
            while(k<limit&&old->diff[k].pc==f->diff[k].pc&&
                  old->diff[k].taken==f->diff[k].taken)k++;
            if(k<limit&&old->diff[k].pc==f->diff[k].pc&&
               old->diff[k].taken!=f->diff[k].taken){
                diverged++;
                if(!found||k>best_len){
                    found=true;best_len=k;best_mask=f->diff[k].mem_mask;
                    best_truncated=old->diff_truncated;
                }
            }
        }
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-literal-invocation-diff ns=%" PRId64 " rank=%u complete_same=%u diverged=%u prefix=%u mask=%u current_count=%u current_truncated=%u prior_truncated=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),rank,same,diverged,best_len,best_mask,
            f->diff_count,f->diff_truncated,best_truncated);
    }
}''')
edit("                if((unsigned)i+1!=literal_depth)literal_resyncs++;",
     "                if((unsigned)i+1!=literal_depth)literal_resyncs++;\n                else diff_complete(&literal_calls[i]);")
edit("void HELPER(egold_literal_branch)(uint32_t taken){",r'''void HELPER(egold_literal_branch)(uint32_t taken){
    if(diff_enabled()){
        for(int i=(int)literal_depth-1;i>=0;i--){
            LiteralCall *f=&literal_calls[i];
            if(f->nesting!=literal_nesting)continue;
            if(f->diff_count>=LITERAL_DIFF_PREFIX){f->diff_truncated=true;break;}
            unsigned mask=0;
            unsigned classes[]={literal_flag_mem,literal_flag_inputs.left_mem,
                literal_flag_inputs.right_mem,literal_flag_inputs.left_ram_source,
                literal_flag_inputs.right_ram_source};
            for(unsigned j=0;j<ARRAY_SIZE(classes);j++)
                if(classes[j]>=1&&classes[j]<=5)mask|=1u<<classes[j];
            f->diff[f->diff_count++]=(LiteralDiffBranch){literal_current_pc,!!taken,mask};
            break;
        }
    }''')
edit("    literal_branch_reported=true;",
     "    literal_branch_reported=true;\n    literal_invocation_compare();")
p.write_text(s)
