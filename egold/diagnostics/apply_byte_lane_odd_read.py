#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Match shadow read byte lanes to actual pinned C166 word helpers.

The direct external odd-word low byte comes from the CPU code access, not
adjacent data memory. Mark it unknown instead of inventing code provenance.
Only category metadata changes; no guest values or addresses are emitted.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p=root/"target/c166/helper.h"
p.write_text(p.read_text()+"\nDEF_HELPER_3(egold_lane_load_word_footprint, i32, env, i32, i32)\n")
p=root/"target/c166/op_helper.c"
p.write_text(p.read_text()+r'''
uint32_t HELPER(egold_lane_load_word_footprint)(CPUC166State *env,uint32_t addr,uint32_t direct)
{
    if(!(addr&1))return HELPER(egold_lane_mem_read)(addr,2);
    const C166CPU *cpu=env_archcpu(env);
    uint32_t result;
    unsigned kind;
    if(!direct){
        /* Indirect odd word zero-extends the addressed byte to low lane. */
        kind=0;
        result=HELPER(egold_lane_mem_read)(addr,1)&0x00ff00ffu;
    }else if(c166_cpu_is_internal(cpu,addr)){
        kind=1;
        result=HELPER(egold_lane_mem_read)(addr&~1,2);
    }else{
        bool xbus=c166_cpu_is_xbus_ram(cpu,addr);
        kind=xbus?2:3;
        uint32_t high=HELPER(egold_lane_mem_read)(addr,1)&0x00ff00ffu;
        result=(high<<8)|(xbus?0:LANE_UNKNOWN);
    }
    static uint32_t counts[4];
    uint32_t n=counts[kind];if(n<UINT32_MAX)n=++counts[kind];
    if(n&&(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-lane-odd-read ns=%" PRId64 " kind=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),kind,n);
    if(g_strcmp0(g_getenv("EGOLD_LANE_ODD_READ_VERIFY"),"1")==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-synthetic-odd-read kind=%u low=%u high=%u low_origin=%u high_origin=%u\n",
            kind,result&255,(result>>8)&255,(result>>16)&255,(result>>24)&255);
    return result;
}
''')
edit("target/c166/translate.c",
     "    gen_helper_load_word(value, tcg_env, addr);\n    lane_load_mem(value,addr,false);",
     """    gen_helper_load_word(value, tcg_env, addr);
    if(lane_on()){
        TCGv_i32 tag=tcg_temp_new_i32();
        gen_helper_egold_lane_load_word_footprint(tag,tcg_env,addr,tcg_constant_i32(0));
        lane_bind(value,tag);
    }""")
edit("target/c166/translate.c",
     "    gen_helper_load_direct_word(value, tcg_env, addr, tcg_constant_i32(ctx->next_pc));\n    lane_load_mem(value,addr,false);",
     """    gen_helper_load_direct_word(value, tcg_env, addr, tcg_constant_i32(ctx->next_pc));
    if(lane_on()){
        TCGv_i32 tag=tcg_temp_new_i32();
        gen_helper_egold_lane_load_word_footprint(tag,tcg_env,addr,tcg_constant_i32(1));
        lane_bind(value,tag);
    }""")
