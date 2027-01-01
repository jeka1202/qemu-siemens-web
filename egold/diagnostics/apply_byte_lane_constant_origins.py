#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe constant/ALU/RAM transport for otherwise unlabelled operands.

Origin bit128 is a mutually exclusive diagnostic category in this mode;
ordinary FFS and runtime-touch observers must be disabled. Base origin
mask and guest execution are unchanged. No values or addresses are emitted.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(p,a,b):
    s=p.read_text()
    assert s.count(a)==1,(p,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p=root/"target/c166/translate.c"
edit(p,"    return tcg_constant_i32(tcgv_i32_temp(v)->kind==TEMP_CONST?0:0x2020);",
r'''    bool constant=tcgv_i32_temp(v)->kind==TEMP_CONST;
    bool mode=g_strcmp0(g_getenv("EGOLD_LANE_CONSTANT_ORIGINS"),"1")==0 &&
        g_strcmp0(g_getenv("EGOLD_LANE_RUNTIME_TOUCH"),"1")!=0 &&
        !g_getenv("EGOLD_LANE_FFS_RANGES");
    return tcg_constant_i32(constant?(mode?0x80800000u:0u):0x2020u);''')
p=root/"target/c166/op_helper.c"
a="static unsigned lane_origin_union(unsigned packed){"
edit(p,a,r'''static bool lane_const_origin_enabled(void)
{
    return g_strcmp0(g_getenv("EGOLD_LANE_CONSTANT_ORIGINS"),"1")==0 &&
        g_strcmp0(g_getenv("EGOLD_LANE_RUNTIME_TOUCH"),"1")!=0 &&
        !g_getenv("EGOLD_LANE_FFS_RANGES");
}
'''+a)
edit(p,"            if(t&LANE_NOR)t|=LM_RAM_TRANSIT<<16;",
     "            if((t&LANE_NOR)||(lane_const_origin_enabled()&&(t&0x00800000u)))t|=LM_RAM_TRANSIT<<16;")
edit(p,"    if(tag&LANE_NOR)meta|=LM_ALU_TRANSIT;",
     "    if((tag&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;")
edit(p,"    unsigned meta=lane_origin_union(tag);if(lane_union(tag)&LANE_NOR)meta|=LM_ALU_TRANSIT;",
     "    unsigned meta=lane_origin_union(tag);if((lane_union(tag)&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;")
