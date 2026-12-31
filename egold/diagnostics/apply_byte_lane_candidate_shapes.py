#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify actual translated operand forms and bounded structural age.

No operand values, addresses, instruction encodings, branch truth, or
protected contents. A kind indicates how the operand reached this instruction,
not the complete ancestry or a proven error predicate.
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
p.write_text(p.read_text()+"\nDEF_HELPER_2(egold_lane_flag_kinds, void, i32, i32)\n")
p="target/c166/op_helper.c"
after(p,"static unsigned lane_left[5],lane_right[5];",r'''
static unsigned lane_left_kind[5],lane_right_kind[5];
''')
after(p,"        lane_forms[i]=LF_UNKNOWN;lane_left[i]=lane_right[i]=0;",
      "\n        lane_left_kind[i]=lane_right_kind[i]=16;")
edit(p,"static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right);",
     "static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk);")
edit(p,"void HELPER(egold_lane_cond)(uint32_t mask)",r'''
void HELPER(egold_lane_flag_kinds)(uint32_t mask,uint32_t kinds)
{
    for(unsigned i=0;i<5;i++)if(mask&(1u<<i)){
        lane_left_kind[i]=kinds&31;lane_right_kind[i]=(kinds>>8)&31;
    }
}
void HELPER(egold_lane_cond)(uint32_t mask)''')
edit(p,"        unsigned forms=0,left=0,right=0;",
     "        unsigned forms=0,left=0,right=0,lk=0,rk=0;")
after(p,"            forms|=lane_forms[i];left|=lane_left[i];right|=lane_right[i];",
      "\n            lk|=lane_left_kind[i];rk|=lane_right_kind[i];")
edit(p,"        lane_control_condition(sources&255,mask,forms,left,right);",
     "        lane_control_condition(sources&255,mask,forms,left,right,lk,rk);")
edit(p,"    if(lane_control_enabled())lane_control_condition(sources&255,0,LF_BIT,sources&255,0);",
     "    if(lane_control_enabled())lane_control_condition(sources&255,0,LF_BIT,sources&255,0,16,0);")
edit(p,"    for(unsigned i=0;i<5;i++){lane_forms[i]=LF_CONSTANT;lane_left[i]=lane_right[i]=0;}",
     "    for(unsigned i=0;i<5;i++){lane_forms[i]=LF_CONSTANT;lane_left[i]=lane_right[i]=0;lane_left_kind[i]=lane_right_kind[i]=0;}")
edit(p,"    unsigned kind,tag,flags,forms,left,right;\n} LaneRegion;",
     "    unsigned kind,tag,flags,forms,left,right,left_kind,right_kind;\n    uint64_t created;\n} LaneRegion;")
after(p,"static unsigned lane_pending_flags,lane_pending_forms,lane_pending_left,lane_pending_right;",r'''
static unsigned lane_condition_lk,lane_condition_rk,lane_pending_lk,lane_pending_rk;
''')
edit(p,"static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right)\n{",
     "static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk)\n{")
after(p,"    lane_condition_forms=forms;lane_condition_left=left;lane_condition_right=right;",
      "\n    lane_condition_lk=lk;lane_condition_rk=rk;")
edit(p,"        .left=known?lane_condition_left:0,.right=known?lane_condition_right:0});",
     "        .left=known?lane_condition_left:0,.right=known?lane_condition_right:0,\n        .left_kind=known?lane_condition_lk:16,.right_kind=known?lane_condition_rk:16,.created=literal_seq});")
after(p,"    lane_pending_right=known?lane_condition_right:0;",
      "\n    lane_pending_lk=known?lane_condition_lk:16;lane_pending_rk=known?lane_condition_rk:16;")
edit(p,"        .forms=lane_pending_forms,.left=lane_pending_left,.right=lane_pending_right});",
     "        .forms=lane_pending_forms,.left=lane_pending_left,.right=lane_pending_right,\n        .left_kind=lane_pending_lk,.right_kind=lane_pending_rk,.created=literal_seq});")
edit(p,"static void lane_control_report(void)\n{",r'''
static unsigned lane_age_bin(uint64_t n)
{
    return n<=8?0:n<=64?1:n<=512?2:n<=4096?3:n<=32768?4:5;
}
static unsigned lane_span_bin(const LaneRegion *r)
{
    if(r->kind!=1)return 0;
    uint32_t n=r->hi-r->lo;
    return n<=8?1:n<=32?2:n<=128?3:n<=512?4:5;
}
static void lane_control_report(void)
{''')
after(p,"                r->flags&31,r->forms&255,r->left&255,r->right&255);",r'''
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-lane-candidate-shape ns=%" PRId64 " event=%u rank=%u kind=%u classes=%u flags=%u forms=%u left_kind=%u right_kind=%u age=%u span=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
                lane_frame_rank(r->frame),r->kind-1,r->tag&255,
                r->flags&31,r->forms&255,r->left_kind&31,r->right_kind&31,
                lane_age_bin(literal_seq-r->created),lane_span_bin(r));
''')
p="target/c166/translate.c"
edit(p,"typedef struct { TCGv_i32 value, tag; } LaneTemp;",
     "typedef struct { TCGv_i32 value, tag; unsigned kind; } LaneTemp;")
edit(p,"static void lane_bind(TCGv_i32 v, TCGv_i32 t) {\n    if(lane_temp_count<ARRAY_SIZE(lane_temps))\n        lane_temps[lane_temp_count++]=(LaneTemp){v,t};\n}",r'''
/* Actual translated transport by operand, not a guest value. */
static unsigned lane_kind(TCGv_i32 v) {
    for(unsigned i=lane_temp_count;i>0;i--)
        if(lane_temps[i-1].value==v) return lane_temps[i-1].kind;
    return tcgv_i32_temp(v)->kind==TEMP_CONST?1:16;
}
static void lane_bind_kind(TCGv_i32 v,TCGv_i32 t,unsigned kind) {
    if(lane_temp_count<ARRAY_SIZE(lane_temps))
        lane_temps[lane_temp_count++]=(LaneTemp){v,t,kind};
}
static void lane_bind(TCGv_i32 v, TCGv_i32 t) {
    lane_bind_kind(v,t,8);
}
static TCGv_i32 lane_operand_kinds(TCGv_i32 a,TCGv_i32 b) {
    return tcg_constant_i32(lane_kind(a)|(lane_kind(b)<<8));
}
''')
# Inject known transport where actual TCG data temporaries are created.
f=root/p;s=f.read_text()
def local_edit(name,a,b):
    global s
    st=s.index("static void "+name+"(");en=s.index("\n}",st)
    body=s[st:en];assert body.count(a)==1,(name,a,body.count(a))
    s=s[:st]+body.replace(a,b,1)+s[en:]
local_edit("lane_load_reg","lane_bind(v,t);","lane_bind_kind(v,t,2);")
local_edit("lane_load_mem","lane_bind(v,t);","lane_bind_kind(v,t,4);")
local_edit("lane_extend_tag","lane_bind(result,t);","lane_bind_kind(result,t,lane_kind(v)|8);")
f.write_text(s)
after(p,"        tcg_constant_i32(1),lane_tag(value),tcg_constant_i32(0));",
      "\n    if(lane_on())gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2|16),tcg_constant_i32(lane_kind(value)));")
after(p,"            lane_tag(value),tcg_constant_i32(0));",
      "\n        gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2),tcg_constant_i32(lane_kind(value)));")
after(p,"                gen_helper_egold_lane_flag_meta(tcg_constant_i32(1|2),tcg_constant_i32(8),lane_tag(a),lane_tag(b));",
      "\n                gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2),lane_operand_kinds(a,b));")
after(p,"                    tcg_constant_i32(op==ALU_CMP?2:4),lane_tag(a),lane_tag(b));",
      "\n                gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2|4|8),lane_operand_kinds(a,b));")
after(p,"                tcg_constant_i32(0),lane_tag(b));",
      "\n            gen_helper_egold_lane_flag_kinds(tcg_constant_i32(16),tcg_constant_i32(lane_kind(b)<<8));")
after(p,"            lane_tag(bit),tcg_constant_i32(0));",
      "\n        gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2),tcg_constant_i32(lane_kind(bit)));")
after(p,"            lane_tag(pair->target_value),lane_tag(pair->source_value));",
      "\n        gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2|4|8),lane_operand_kinds(pair->target_value,pair->source_value));")
# Known constants have no operand transport. Clear unknown defaults exactly
# inside the metadata helper when form==constant.
p="target/c166/op_helper.c"
after(p,"        lane_left[i]=lane_union(left);lane_right[i]=lane_union(right);",
      "\n        if(form==LF_CONSTANT)lane_left_kind[i]=lane_right_kind[i]=0;")
