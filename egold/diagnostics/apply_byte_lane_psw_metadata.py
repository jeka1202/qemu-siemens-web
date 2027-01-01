#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Preserve abstract flag metadata across verified PSW stack save/restore.
No guest state changes, addresses, flags' values or branch outcomes logged.
Only a dedicated synthetic fixture enables the optional Z metadata report.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"target/c166/op_helper.c"
s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
fields=("lane_forms","lane_left","lane_right","lane_left_kind","lane_right_kind",
        "lane_flag_origin","lane_left_origin","lane_right_origin")
edit("typedef struct { unsigned flags[5]; } LaneSavedPsw;",
     "typedef struct { unsigned flags[5]; "+" ".join("unsigned "+x+"[5];" for x in fields)+" } LaneSavedPsw;")
# This is deliberately disabled in normal and real-firmware runs.
helper=r'''
static void lane_psw_fixture_report(const char *phase)
{
    if(g_strcmp0(g_getenv("EGOLD_SYNTHETIC_PSW_METADATA"),"1")!=0)return;
    qemu_log_mask(LOG_GUEST_ERROR,
       "egold-synthetic-psw-meta %s z_classes=%u form=%u left=%u right=%u left_kind=%u right_kind=%u origin=%u left_origin=%u right_origin=%u\n",
       phase,lane_flags[1],lane_forms[1],lane_left[1],lane_right[1],
       lane_left_kind[1],lane_right_kind[1],lane_flag_origin[1],lane_left_origin[1],lane_right_origin[1]);
}
'''
edit("void egold_lane_native_push_psw(uint32_t addr)\n{",helper+"void egold_lane_native_push_psw(uint32_t addr)\n{")
a="    memcpy(saved->flags,lane_flags,sizeof(lane_flags));"
edit(a,a+"\n"+"\n".join("    memcpy(saved->"+x+","+x+",sizeof("+x+"));" for x in fields)+'\n    lane_psw_fixture_report("save");')
# Report handler state before the existing conservative invalidation.
a="    lane_meta_unknown(31);\n    memset(lane_flag_origin,0,sizeof(lane_flag_origin));"
st=s.index("void egold_lane_native_restore_psw(")
en=s.index("\n}",st)
body=s[st:en]
assert body.count(a)==1
body=body.replace(a,'    lane_psw_fixture_report("before-restore");\n'+a,1)
a="        memcpy(lane_flags,saved->flags,sizeof(lane_flags));"
assert body.count(a)==1
body=body.replace(a,a+"\n"+"\n".join("        memcpy("+x+",saved->"+x+",sizeof("+x+"));" for x in fields)+'\n        lane_psw_fixture_report("restored");',1)
s=s[:st]+body+s[en:]
p.write_text(s)
