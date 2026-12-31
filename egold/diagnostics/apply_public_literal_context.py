#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded structural context for the already confirmed fixed public literal.
Record call/return relations internally, no raw PC, register, stack, target,
or memory values exported. Pointer tag is only an exact fixed-literal
candidate (near DPP, segment/offset or page/offset), not causality.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"target/c166/helper.h";s=p.read_text()
p.write_text(s+"\nDEF_HELPER_2(egold_literal_step, void, env, i32)\nDEF_HELPER_5(egold_literal_control, void, env, i32, i32, i32, i32)\n")
p=root/"target/c166/op_helper.c";s=p.read_text()
if '#include "qemu/bswap.h"' not in s:
    s=s.replace('#include "qemu/osdep.h"','#include "qemu/osdep.h"\\n#include "qemu/bswap.h"',1)
a="void HELPER(egold_public_literal_read)(uint32_t address,uint32_t width,uint32_t data)"
assert s.count(a)==1
context=r'''
typedef struct {
    uint32_t caller,target,ret,nesting;
    uint64_t seq;
    bool candidate;
} LiteralCall;
static LiteralCall literal_calls[256];
static unsigned literal_depth,literal_resyncs,literal_return_matches;
static uint32_t literal_sites[64],literal_current_pc,literal_nesting;
static unsigned literal_site_count;
static uint64_t literal_seq;
static bool literal_pointer_candidate(CPUC166State *env)
{
    static bool initialized,valid;
    static uint32_t offset;
    if(!initialized){
        initialized=true;
        const char *input=g_getenv("EGOLD_LITERAL_OFFSET");
        char *end=NULL;
        if(input&&*input){
            uint64_t n=g_ascii_strtoull(input,&end,10);
            if(end&&!*end&&n<=0x800000-14){offset=n;valid=true;}
        }
    }
    if(!valid||!env->gpr)return false;
    /* Only equality to the known public string address. No register values
     * stored or emitted. These are candidate encodings, not dataflow. */
    for(unsigned n=0;n<16;n++){
        uint16_t lo=lduw_le_p(env->gpr+2*n);
        uint32_t addr=env->dpp_base[lo>>14]|(lo&0x3fff);
        if(addr<0x1000000&&(addr&0x7fffff)==offset)return true;
        if(n<15){
            uint16_t hi=lduw_le_p(env->gpr+2*n+2);
            addr=((uint32_t)hi<<16)|lo;
            if(hi<=0xff&&(addr&0x7fffff)==offset)return true;
            addr=((uint32_t)hi<<14)|lo;
            if(hi<=0x3ff&&lo<=0x3fff&&(addr&0x7fffff)==offset)return true;
        }
    }
    return false;
}
void HELPER(egold_literal_step)(CPUC166State *env,uint32_t pc)
{
    literal_current_pc=pc;literal_seq++;
    if(env->nesting<literal_nesting)
        while(literal_depth&&literal_calls[literal_depth-1].nesting>env->nesting)
            literal_depth--;
    literal_nesting=env->nesting;
}
void HELPER(egold_literal_control)(CPUC166State *env,uint32_t caller,
                                    uint32_t target,uint32_t ret,uint32_t kind)
{
    if(target&1)return;
    if(kind==1){
        if(literal_depth==ARRAY_SIZE(literal_calls)){
            memmove(literal_calls,literal_calls+1,(ARRAY_SIZE(literal_calls)-1)*sizeof(*literal_calls));
            literal_depth--;literal_resyncs++;
        }
        literal_calls[literal_depth++]=(LiteralCall){caller,target,ret,env->nesting,
            literal_seq,literal_pointer_candidate(env)};
    }else{
        for(int i=(int)literal_depth-1;i>=0;i--){
            if(literal_calls[i].nesting<env->nesting)break;
            if(literal_calls[i].nesting==env->nesting&&literal_calls[i].ret==target){
                if((unsigned)i+1!=literal_depth)literal_resyncs++;
                literal_depth=i;literal_return_matches++;return;
            }
        }
        /* A task switch or nonstandard return breaks the inferred chain. */
        literal_resyncs++;
        while(literal_depth&&literal_calls[literal_depth-1].nesting>=env->nesting)
            literal_depth--;
    }
}
static void literal_context_observe(void)
{
    bool seen=false;
    for(unsigned i=0;i<literal_site_count;i++)seen|=literal_sites[i]==literal_current_pc;
    if(!seen&&literal_site_count<ARRAY_SIZE(literal_sites))
        literal_sites[literal_site_count++]=literal_current_pc;
    unsigned depth=0,candidates=0,nearest=0;
    uint64_t gap=0;
    for(int i=(int)literal_depth-1;i>=0;i--){
        LiteralCall *f=&literal_calls[i];
        if(f->nesting!=literal_nesting)continue;
        depth++;
        if(depth==1)gap=literal_seq-f->seq;
        if(f->candidate){candidates++;if(!nearest)nearest=depth;}
    }
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-context ns=%" PRId64 " sites=%u depth=%u matched_returns=%u resyncs=%u pointer_frames=%u nearest=%u gap=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),literal_site_count,depth,literal_return_matches,
        literal_resyncs,candidates,nearest,gap);
}
'''
s=s.replace(a,context+a,1)
a="    coverage|=bits;"
assert s.count(a)==1
s=s.replace(a,a+'\n    if(bits&&g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0)literal_context_observe();',1)
p.write_text(s)
p=root/"target/c166/translate.c";s=p.read_text()
def insert(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,a+b,1)
insert("    ctx->pc = ctx->next_pc;",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0)
        gen_helper_egold_literal_step(tcg_env,tcg_constant_i32(ctx->pc));''')
insert("    check_stack_limit(ctx, C166_TFR_STKOF, is_jump_first ? target : tcg_constant_i32(ctx->next_pc));",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0)
        gen_helper_egold_literal_control(tcg_env,tcg_constant_i32(ctx->pc),target,
            tcg_constant_i32(ctx->next_pc),tcg_constant_i32(1));''')
insert("    check_stack_limit(ctx, C166_TFR_STKUF, target);",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0)
        gen_helper_egold_literal_control(tcg_env,tcg_constant_i32(ctx->pc),target,
            tcg_constant_i32(0),tcg_constant_i32(2));''')
p.write_text(s)
