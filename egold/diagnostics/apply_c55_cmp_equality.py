#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Temporary equality-only observations of NOR/GPR/immediate compare sites.

The observer preserves the actual CMP producer across the same conservative
PSW save/restore path as the other lane metadata. It does not modify guest
state, force a branch, or emit raw guest data. Per-job keyed tokens are
written only to a temporary local file, never to QEMU logs or artifacts.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
def after(path,a,b):edit(path,a,a+b)
h=root/"target/c166/helper.h"
h.write_text(h.read_text()+"\nDEF_HELPER_4(egold_lane_cmp_identity, void, i32, i32, i32, i32)\n")
p="target/c166/op_helper.c"
after(p,'#include "qemu/osdep.h"',r'''
typedef struct {
    uint32_t pc, a, b;
    uint8_t byte, z, valid;
} LaneCmpIdentity;
''')
edit(p,"static unsigned lane_forms[5]={64,64,64,64,64};",r'''
static LaneCmpIdentity lane_cmp_z;
static bool lane_cmp_identity_enabled(void)
{
    const char *key=g_getenv("EGOLD_CMP_EQUALITY_KEY");
    const char *file=g_getenv("EGOLD_CMP_EQUALITY_FILE");
    return key && strlen(key)==64 && file && *file;
}
static unsigned lane_forms[5]={64,64,64,64,64};''')
after(p,"static void lane_meta_unknown(unsigned mask){",
      "\n    if(mask&2)lane_cmp_z.valid=false;")
edit(p,"void HELPER(egold_lane_cond)(uint32_t mask)",r'''
void HELPER(egold_lane_cmp_identity)(uint32_t a,uint32_t b,uint32_t lazy_z,uint32_t byte)
{
    lane_cmp_z.valid=false;
    if(!lane_cmp_identity_enabled() || lane_forms[1]!=LF_COMPARE ||
       !(lane_left[1]&LANE_NOR) || lane_right[1]&LANE_NOR ||
       lane_left_kind[1]!=2 || lane_right_kind[1]!=1)return;
    uint32_t m=byte?0xffu:0xffffu;
    lane_cmp_z=(LaneCmpIdentity){.pc=literal_current_pc,.a=a&m,.b=b&m,
        .byte=!!byte,.z=lazy_z==0,.valid=true};
}
void HELPER(egold_lane_cond)(uint32_t mask)''')
# Preserve the observer only for an already matched PSW stack frame.
a="} LaneSavedPsw;"
file=root/p;s=file.read_text()
assert s.count(a)==1
s=s.replace(a,"LaneCmpIdentity cmp_z; "+a,1);file.write_text(s)
after(p,'    lane_psw_fixture_report("save");','\n    saved->cmp_z=lane_cmp_z;')
after(p,'        lane_psw_fixture_report("restored");','\n        lane_cmp_z=saved->cmp_z;')
after(p,"    uint64_t created;\n","    LaneCmpIdentity cmp;\n    uint32_t branch_pc;\n")
after(p,"static unsigned lane_condition_lm,lane_condition_rm,lane_pending_lm,lane_pending_rm;",
      "\nstatic LaneCmpIdentity lane_condition_cmp,lane_pending_cmp;\nstatic uint32_t lane_pending_branch_pc;")
after(p,"    lane_condition_lm=lm;lane_condition_rm=rm;",
      "\n    lane_condition_cmp=(flags==2 && forms==LF_COMPARE)?lane_cmp_z:(LaneCmpIdentity){0};")
a="        .left_origin=known?lane_condition_lm:0,.right_origin=known?lane_condition_rm:0,.created=literal_seq});"
edit(p,a,"        .left_origin=known?lane_condition_lm:0,.right_origin=known?lane_condition_rm:0,.created=literal_seq,\n        .cmp=known?lane_condition_cmp:(LaneCmpIdentity){0},.branch_pc=literal_current_pc});")
after(p,"    lane_pending_lm=known?lane_condition_lm:0;lane_pending_rm=known?lane_condition_rm:0;",
      "\n    lane_pending_cmp=known?lane_condition_cmp:(LaneCmpIdentity){0};\n    lane_pending_branch_pc=literal_current_pc;")
a="        .left_origin=lane_pending_lm,.right_origin=lane_pending_rm,.created=literal_seq});"
edit(p,a,"        .left_origin=lane_pending_lm,.right_origin=lane_pending_rm,.created=literal_seq,\n        .cmp=lane_pending_cmp,.branch_pc=lane_pending_branch_pc});")
# Use separate keyed tokens per component, no token/secret on stdout/stderr.
edit(p,"static void lane_control_report(void)\n{",r'''
static gchar *lane_cmp_token(unsigned domain,uint32_t value,uint32_t width)
{
    const gchar *key=g_getenv("EGOLD_CMP_EQUALITY_KEY");
    guint8 msg[9]={domain,value,value>>8,value>>16,value>>24,width,width>>8,width>>16,width>>24};
    return g_compute_hmac_for_data(G_CHECKSUM_SHA256,(const guchar*)key,strlen(key),msg,sizeof(msg));
}
static void lane_cmp_write(const LaneRegion *r,unsigned rank)
{
    if(!lane_cmp_identity_enabled() || !r->cmp.valid ||
       r->flags!=2 || r->forms!=LF_COMPARE || !(r->left&LANE_NOR) ||
       r->left_kind!=2 || r->right_kind!=1)return;
    FILE *f=fopen(g_getenv("EGOLD_CMP_EQUALITY_FILE"),"ab");
    if(!f)return;
    gchar *pc=lane_cmp_token(1,r->cmp.pc,r->cmp.byte);
    gchar *a=lane_cmp_token(2,r->cmp.a,r->cmp.byte);
    gchar *b=lane_cmp_token(3,r->cmp.b,r->cmp.byte);
    gchar *z=lane_cmp_token(4,r->cmp.z,0);
    gchar *branch=lane_cmp_token(5,r->branch_pc,r->kind);
    fprintf(f,"%u %u %u %s %s %s %s %s\n",lane_control_reports,rank,r->kind-1,pc,a,b,z,branch);
    fclose(f);g_free(pc);g_free(a);g_free(b);g_free(z);g_free(branch);
}
static void lane_control_report(void)
{''')
after(p,"            tagged++;","\n            lane_cmp_write(r,lane_frame_rank(r->frame));")
# The hook reads the lazy native Z value (architectural Z=1 iff zero), after
# actual compare flags and lane operand forms have been updated.
p="target/c166/translate.c"
after(p,"                gen_helper_egold_lane_flag_kinds(tcg_constant_i32(1|2|4|8),lane_operand_kinds(a,b));",r'''
                if(op==ALU_CMP && g_getenv("EGOLD_CMP_EQUALITY_KEY"))
                    gen_helper_egold_lane_cmp_identity(a,b,cc_z,tcg_constant_i32(is_byte));
''')
# Reset independent diagnostic metadata when the existing lane shadow resets.
p="target/c166/op_helper.c"
after(p,"    memset(lane_flags,0,sizeof(lane_flags));","\n    lane_cmp_z.valid=false;")
