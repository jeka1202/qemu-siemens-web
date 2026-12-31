#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experimental structural control provenance at the fixed public LCD literal.

A forward skipped region or a conditional call gate is stronger than a nearby
branch, but NOT a full control-dependence graph or proof of message causality.
Only coarse categories/counts are logged; no branch outcomes, addresses,
values, identifiers, source bytes or original firmware changes.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
def after(path,a,b):edit(path,a,a+b)
p=root/"target/c166/helper.h"
p.write_text(p.read_text()+"""
DEF_HELPER_3(egold_lane_control_jump, void, i32, i32, i32)
DEF_HELPER_1(egold_lane_control_call, void, i32)
""")
p="target/c166/op_helper.c"
edit(p,"void HELPER(egold_literal_step)(CPUC166State *env,uint32_t pc)",r'''
static bool lane_control_enabled(void);
static void lane_control_step(void);
static void lane_control_enter(uint64_t frame);
static void lane_control_report(void);
static void lane_control_condition(unsigned tag);
static void lane_control_reset(void);
void HELPER(egold_literal_step)(CPUC166State *env,uint32_t pc)''')
after(p,"    literal_nesting=env->nesting;","\n    if(lane_control_enabled())lane_control_step();")
after(p,"            literal_seq,literal_pointer_candidate(env)};",
      "\n        if(lane_control_enabled())lane_control_enter(literal_calls[literal_depth-1].seq);")
after(p,"    coverage|=bits;","\n    if(bits&&lane_control_enabled())lane_control_report();")
after(p,"    if(!mask) return;","\n    if(lane_control_enabled())lane_control_condition(sources&255);")
after(p,"    unsigned sources=lane_union(tag);","\n    if(lane_control_enabled())lane_control_condition(sources&255);")
after(p,"    memset(lane_flags,0,sizeof(lane_flags));","\n    if(lane_control_enabled())lane_control_reset();")
p=root/p
p.write_text(p.read_text()+r'''
typedef struct {
    uint64_t frame;
    uint32_t nesting,lo,hi;
    unsigned kind,tag;
} LaneRegion;
static LaneRegion lane_regions[1024];
static unsigned lane_region_count,lane_region_resync;
static uint64_t lane_condition_seq,lane_pending_call_seq;
static unsigned lane_condition_tag,lane_pending_call_tag;
static unsigned lane_control_reports,lane_control_overflow,lane_region_high_water;
static bool lane_control_enabled(void)
{
    return egold_lane_native_enabled()&&
        g_strcmp0(g_getenv("EGOLD_LANE_CONTROL"),"1")==0&&
        g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0;
}
static void lane_control_reset(void)
{
    lane_region_count=0;
    lane_condition_seq=lane_pending_call_seq=0;
    literal_depth=0;
    literal_resyncs++;
    lane_region_resync=literal_resyncs;
}
static bool lane_frame_alive(uint64_t seq)
{
    if(!seq)return true;
    for(unsigned i=0;i<literal_depth;i++)
        if(literal_calls[i].seq==seq&&literal_calls[i].nesting==literal_nesting)
            return true;
    return false;
}
static void lane_control_step(void)
{
    if(lane_region_resync!=literal_resyncs){
        lane_region_count=0;
        lane_region_resync=literal_resyncs;
    }
    uint64_t current=literal_branch_frame();
    unsigned keep=0;
    for(unsigned i=0;i<lane_region_count;i++){
        LaneRegion r=lane_regions[i];
        if(r.nesting!=literal_nesting || !lane_frame_alive(r.frame))continue;
        if(r.kind==1 && r.frame==current &&
           (literal_current_pc<r.lo || literal_current_pc>=r.hi))continue;
        lane_regions[keep++]=r;
    }
    lane_region_count=keep;
    lane_pending_call_seq=0;
}
static void lane_control_condition(unsigned tag)
{
    lane_condition_seq=literal_seq;
    lane_condition_tag=tag;
}
static unsigned lane_condition_source(void)
{
    return lane_condition_seq==literal_seq?lane_condition_tag:LANE_UNKNOWN;
}
static void lane_region_add(LaneRegion r)
{
    for(unsigned i=0;i<lane_region_count;i++){
        LaneRegion *old=&lane_regions[i];
        if(old->frame==r.frame&&old->kind==r.kind&&old->lo==r.lo&&old->hi==r.hi){
            *old=r;return;
        }
    }
    if(lane_region_count==ARRAY_SIZE(lane_regions)){
        lane_control_overflow++;
        return;
    }
    lane_regions[lane_region_count++]=r;
    lane_region_high_water=MAX(lane_region_high_water,lane_region_count);
}
void HELPER(egold_lane_control_jump)(uint32_t next,uint32_t target,uint32_t taken)
{
    /* Only a real fall-through into a bounded forward skip interval.
     * Taken-forward and backward edges need fuller CFG information. */
    if(!lane_control_enabled()||taken||target<=next||
       (next>>16)!=(target>>16))return;
    lane_region_add((LaneRegion){literal_branch_frame(),literal_nesting,
        next,target,1,lane_condition_source()});
}
void HELPER(egold_lane_control_call)(uint32_t taken)
{
    if(!lane_control_enabled()||!taken)return;
    lane_pending_call_seq=literal_seq;
    lane_pending_call_tag=lane_condition_source();
}
static void lane_control_enter(uint64_t frame)
{
    if(lane_pending_call_seq!=literal_seq)return;
    lane_pending_call_seq=0;
    lane_region_add((LaneRegion){frame,literal_nesting,0,0,2,lane_pending_call_tag});
}
static unsigned lane_frame_relation(uint64_t frame)
{
    unsigned rank=0;
    for(int i=(int)literal_depth-1;i>=0;i--){
        if(literal_calls[i].nesting!=literal_nesting)continue;
        if(literal_calls[i].seq==frame)return MIN(rank,2);
        rank++;
    }
    return frame?2:MIN(rank,2);
}
static void lane_control_report(void)
{
    if(lane_control_reports>=16)return;
    lane_control_reports++;
    unsigned counts[2]={0},tags[2]={0};
    unsigned groups[3][2][256]={0};
    for(unsigned i=0;i<lane_region_count;i++){
        LaneRegion *r=&lane_regions[i];
        if(r->kind<1||r->kind>2)continue;
        counts[r->kind-1]++;
        tags[r->kind-1]|=r->tag;
        groups[lane_frame_relation(r->frame)][r->kind-1][r->tag&255]++;
    }
    qemu_log_mask(LOG_GUEST_ERROR,
       "egold-lane-control ns=%" PRId64 " event=%u forward=%u forward_classes=%u calls=%u call_classes=%u overflow=%u\n",
       qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
       counts[0],tags[0],counts[1],tags[1],lane_control_overflow);
    qemu_log_mask(LOG_GUEST_ERROR,
       "egold-lane-control-capacity ns=%" PRId64 " event=%u high_water=%u dropped=%u\n",
       qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
       lane_region_high_water,lane_control_overflow);
    qemu_log_mask(LOG_GUEST_ERROR,
       "egold-lane-shadow-capacity ns=%" PRId64 " event=%u high_water=%u dropped=%u\n",
       qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
       lane_cells_high_water,lane_cells_dropped);
    for(unsigned rel=0;rel<3;rel++)for(unsigned kind=0;kind<2;kind++)
        for(unsigned tag=0;tag<256;tag++)if(groups[rel][kind][tag])
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-lane-control-detail ns=%" PRId64 " event=%u relation=%u kind=%u classes=%u count=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
                rel,kind,tag,groups[rel][kind][tag]);
}
''')
p="target/c166/translate.c"
edit(p,"static void jump_if(DisasContext *ctx, DisasCondition condition, uint32_t target) {",r'''
static bool lane_control_on(void)
{
    return lane_on()&&g_strcmp0(g_getenv("EGOLD_LANE_CONTROL"),"1")==0&&
        g_strcmp0(g_getenv("EGOLD_LITERAL_CONTEXT"),"1")==0;
}
static void lane_control_jump(DisasContext *ctx,DisasCondition c,uint32_t target)
{
    if(!lane_control_on()||c.cond==TCG_COND_ALWAYS)return;
    TCGv_i32 taken=tcg_temp_new_i32();
    tcg_gen_setcondi_i32(c.cond,taken,c.value,0);
    gen_helper_egold_lane_control_jump(tcg_constant_i32(ctx->next_pc),
        tcg_constant_i32(target),taken);
}
static void lane_control_call(DisasCondition c)
{
    if(!lane_control_on()||c.cond==TCG_COND_ALWAYS)return;
    TCGv_i32 taken=tcg_temp_new_i32();
    tcg_gen_setcondi_i32(c.cond,taken,c.value,0);
    gen_helper_egold_lane_control_call(taken);
}
static void jump_if(DisasContext *ctx, DisasCondition condition, uint32_t target) {
    lane_control_jump(ctx,condition,target);''')
after(p,"    if(lane_on())gen_helper_egold_lane_bit_cond(lane_tag(condition.value));",
      "\n    lane_control_jump(ctx,condition,target);")
# Earlier diagnostics insert helpers between a translator's signature and
# its first original statement. Match within the exact function, not a
# presumed adjacent signature.
def local_edit(name,a,b):
    file=root/p;s=file.read_text()
    start=s.index("static bool trans_"+name+"(")
    end=s.index("\n}",start)
    body=s[start:end]
    assert body.count(a)==1,(name,a,body.count(a))
    file.write_text(s[:start]+body.replace(a,b,1)+s[end:])
local_edit("CALLI","    DisasCondition condition = test_condition(a->cond);",
           "    DisasCondition condition = test_condition(a->cond);\n    lane_control_call(condition);")
local_edit("CALLA","    TCGLabel *skipped = skip_unless(ctx, condition, JUMP_CYCLES);",
           "    lane_control_call(condition);\n    TCGLabel *skipped = skip_unless(ctx, condition, JUMP_CYCLES);")
