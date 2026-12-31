#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Add actual flag producer and operand *categories* to live candidate regions.

This is an opt-in structural clue, not a full CFG or proof of an error
predicate. Never logs guest addresses, values, opcodes, branch truth or raw
traces. Multi-flag conditions preserve union of forms and abstract origins.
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
p.write_text(p.read_text()+"\nDEF_HELPER_4(egold_lane_flag_meta, void, i32, i32, i32, i32)\n")
p="target/c166/op_helper.c"
edit(p,"static void lane_control_condition(unsigned tag);",
     "static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right);")
after(p,"static unsigned lane_cells_high_water,lane_cells_dropped;",r'''
/* Independent bits for abstract producer form, not native opcode. */
enum { LF_MOVE=1, LF_COMPARE=2, LF_ARITH=4, LF_LOGIC=8, LF_BIT=16,
       LF_CONSTANT=32, LF_UNKNOWN=64, LF_SOURCE_TEST=128 };
static unsigned lane_forms[5]={64,64,64,64,64};
static unsigned lane_left[5],lane_right[5];
static void lane_meta_unknown(unsigned mask){
    for(unsigned i=0;i<5;i++)if(mask&(1u<<i)){
        lane_forms[i]=LF_UNKNOWN;lane_left[i]=lane_right[i]=0;
    }
}
''')
after(p,"    for(unsigned i=0;i<5;i++) if(mask&(1u<<i)) lane_flags[i]=t;",
      "\n    lane_meta_unknown(mask);")
edit(p,"void HELPER(egold_lane_cond)(uint32_t mask)",r'''
void HELPER(egold_lane_flag_meta)(uint32_t mask,uint32_t form,uint32_t left,uint32_t right)
{
    for(unsigned i=0;i<5;i++)if(mask&(1u<<i)){
        lane_forms[i]=form;
        lane_left[i]=lane_union(left);lane_right[i]=lane_union(right);
    }
}
void HELPER(egold_lane_cond)(uint32_t mask)''')
# Only the flag-condition helper (not the direct bit-condition helper).
pobj=root/p;s=pobj.read_text()
start=s.index("void HELPER(egold_lane_cond)(uint32_t mask)")
end=s.index("\n}",start)
part=s[start:end]
old="    if(lane_control_enabled())lane_control_condition(sources&255);"
assert part.count(old)==1
part=part.replace(old,r'''    if(lane_control_enabled()){
        unsigned forms=0,left=0,right=0;
        for(unsigned i=0;i<5;i++)if(mask&(1u<<i)){
            forms|=lane_forms[i];left|=lane_left[i];right|=lane_right[i];
        }
        lane_control_condition(sources&255,mask,forms,left,right);
    }''')
pobj.write_text(s[:start]+part+s[end:])
edit(p,"    if(lane_control_enabled())lane_control_condition(sources&255);",
     "    if(lane_control_enabled())lane_control_condition(sources&255,0,LF_BIT,sources&255,0);")
# Native PSW restoration is not validated; never retain old form metadata.
after(p,"    if(!egold_lane_native_enabled())return;\n    RCU_READ_LOCK_GUARD();\n    uint8_t *key=lane_psw_key(addr);",
      "\n    lane_meta_unknown(31);")
after(p,"void egold_lane_native_flags_unknown(void)\n{\n    if(!egold_lane_native_enabled())return;",
      "\n    lane_meta_unknown(31);")
after(p,"    memset(lane_flags,0,sizeof(lane_flags));",
      "\n    for(unsigned i=0;i<5;i++){lane_forms[i]=LF_CONSTANT;lane_left[i]=lane_right[i]=0;}")
edit(p,"    unsigned kind,tag;\n} LaneRegion;",
     "    unsigned kind,tag,flags,forms,left,right;\n} LaneRegion;")
after(p,"static unsigned lane_condition_tag,lane_pending_call_tag;",r'''
static unsigned lane_condition_flags,lane_condition_forms,lane_condition_left,lane_condition_right;
static unsigned lane_pending_flags,lane_pending_forms,lane_pending_left,lane_pending_right;
''')
edit(p,"""static void lane_control_condition(unsigned tag)
{
    lane_condition_seq=literal_seq;
    lane_condition_tag=tag;
}""",r'''static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right)
{
    lane_condition_seq=literal_seq;
    lane_condition_tag=tag;lane_condition_flags=flags;
    lane_condition_forms=forms;lane_condition_left=left;lane_condition_right=right;
}''')
edit(p,"""    lane_region_add((LaneRegion){literal_branch_frame(),literal_nesting,
        next,target,1,lane_condition_source()});""",r'''    bool known=lane_condition_seq==literal_seq;
    lane_region_add((LaneRegion){
        .frame=literal_branch_frame(),.nesting=literal_nesting,.lo=next,.hi=target,
        .kind=1,.tag=lane_condition_source(),
        .flags=known?lane_condition_flags:0,.forms=known?lane_condition_forms:LF_UNKNOWN,
        .left=known?lane_condition_left:0,.right=known?lane_condition_right:0});''')
after(p,"    lane_pending_call_tag=lane_condition_source();",r'''
    bool known=lane_condition_seq==literal_seq;
    lane_pending_flags=known?lane_condition_flags:0;
    lane_pending_forms=known?lane_condition_forms:LF_UNKNOWN;
    lane_pending_left=known?lane_condition_left:0;
    lane_pending_right=known?lane_condition_right:0;''')
edit(p,"    lane_region_add((LaneRegion){frame,literal_nesting,0,0,2,lane_pending_call_tag});",r'''    lane_region_add((LaneRegion){.frame=frame,.nesting=literal_nesting,
        .kind=2,.tag=lane_pending_call_tag,.flags=lane_pending_flags,
        .forms=lane_pending_forms,.left=lane_pending_left,.right=lane_pending_right});''')
# Group output has no control target. A bounded rank is only shadow-frame depth.
edit(p,"static unsigned lane_frame_relation(uint64_t frame)\n{",r'''
static unsigned lane_frame_rank(uint64_t frame)
{
    unsigned rank=0;
    for(int i=(int)literal_depth-1;i>=0;i--){
        if(literal_calls[i].nesting!=literal_nesting)continue;
        if(literal_calls[i].seq==frame)return MIN(rank,16);
        rank++;
    }
    return frame?16:MIN(rank,16);
}
static unsigned lane_frame_relation(uint64_t frame)
{''')
after(p,"    unsigned groups[3][2][256]={0};",r'''
    unsigned tagged=0;
''')
after(p,"        groups[lane_frame_relation(r->frame)][r->kind-1][r->tag&255]++;",r'''
        if(r->tag && tagged<64){
            tagged++;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-lane-candidate ns=%" PRId64 " event=%u rank=%u kind=%u classes=%u flags=%u forms=%u left=%u right=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
                lane_frame_rank(r->frame),r->kind-1,r->tag&255,
                r->flags&31,r->forms&255,r->left&255,r->right&255);
        }''')
# Actual emitted candidate masks are bounded. Declare if any were omitted.
after(p,"       lane_cells_high_water,lane_cells_dropped);",r'''
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-lane-candidate-capacity ns=%" PRId64 " event=%u emitted=%u capped=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,tagged,(unsigned)(tagged==64));''')
p="target/c166/translate.c"
# Metadata helper carries the same translated sources as native flag helpers.
after(p,"    lane_flag_tag(1|2|16,value);",r'''
    if(lane_on())gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2|16),
        tcg_constant_i32(1),lane_tag(value),tcg_constant_i32(0));
''')
after(p,"    lane_flag_tag(1|2,value);",r'''
    if(lane_on()){
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2),tcg_constant_i32(1),
            lane_tag(value),tcg_constant_i32(0));
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(16),tcg_constant_i32(32),
            tcg_constant_i32(0),tcg_constant_i32(0));
    }
''')
after(p,"                gen_helper_egold_lane_flags(tcg_constant_i32(4|8),tcg_constant_i32(0));",r'''
                gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2),tcg_constant_i32(8),lane_tag(a),lane_tag(b));
                gen_helper_egold_lane_flag_meta(tcg_constant_i32(4|8),tcg_constant_i32(32),tcg_constant_i32(0),tcg_constant_i32(0));
''')
after(p,"                gen_helper_egold_lane_flags(tcg_constant_i32(1|2|4|8),lane_result);",r'''
                gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2|4|8),
                    tcg_constant_i32(op==ALU_CMP?2:4),lane_tag(a),lane_tag(b));
''')
after(p,"            gen_helper_egold_lane_flags(tcg_constant_i32(16),lane_tag(b));",r'''
            gen_helper_egold_lane_flag_meta(tcg_constant_i32(16),tcg_constant_i32(128),
                tcg_constant_i32(0),lane_tag(b));
''')
after(p,"        lane_flag_tag(1|2,bit);",r'''
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2),tcg_constant_i32(16),
            lane_tag(bit),tcg_constant_i32(0));
''')
after(p,"        gen_helper_egold_lane_flags(tcg_constant_i32(1|2|4|8),label);",r'''
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2|4|8),tcg_constant_i32(16),
            lane_tag(pair->target_value),lane_tag(pair->source_value));
''')

after(p,"        gen_helper_egold_lane_flags(tcg_constant_i32(4|8|16),tcg_constant_i32(0));",r'''
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(4|8|16),tcg_constant_i32(32),
            tcg_constant_i32(0),tcg_constant_i32(0));
''')
# Exact scope avoids the extend-byte E-flag hook with the same statement.
f=root/p;s=f.read_text();start=s.index("static void set_bit_pair_flags(");end=s.index("\n}",start)
body=s[start:end];a="        gen_helper_egold_lane_flags(tcg_constant_i32(16),tcg_constant_i32(0));"
assert body.count(a)==1
body=body.replace(a,a+r'''
        gen_helper_egold_lane_flag_meta(tcg_constant_i32(16),tcg_constant_i32(32),
            tcg_constant_i32(0),tcg_constant_i32(0));
''',1)
f.write_text(s[:start]+body+s[end:])
