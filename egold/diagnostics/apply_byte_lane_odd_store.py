#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Follow the pinned C166 helper's actual store footprint in provenance only.

Physical reference: egold-dev unit/cpu-access/test.c, odd external word writes.
No guest values or addresses are emitted. The old helper's two-byte shadow write
did not match odd external stores, nor the alignment of odd internal stores.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p=root/"target/c166/helper.h"
p.write_text(p.read_text()+"\nDEF_HELPER_3(egold_lane_store_word_footprint, void, env, i32, i32)\n")
p=root/"target/c166/op_helper.c"
p.write_text(p.read_text()+r'''
/* The real store already happened. Follow op_helper.c HELPER(store_word),
 * including the two distinct odd-address paths. Only shadow state changes. */
void HELPER(egold_lane_store_word_footprint)(CPUC166State *env,uint32_t addr,uint32_t tag)
{
    const C166CPU *cpu=env_archcpu(env);
    bool odd=addr&1;
    bool external=odd&&!c166_cpu_is_internal(cpu,addr)&&!c166_cpu_is_xbus_ram(cpu,addr);
    if(external){
        bool verify=g_strcmp0(g_getenv("EGOLD_LANE_ODD_VERIFY"),"1")==0;
        unsigned left=0,next=0;
        if(verify){
            left=HELPER(egold_lane_mem_read)(addr-1,1);
            next=HELPER(egold_lane_mem_read)(addr+1,1);
        }
        /* Shift both the base byte tag and its corresponding metadata byte. */
        HELPER(egold_lane_mem_write)(addr,1,tag>>8);
        if(verify){
            unsigned expected=((tag>>8)&0x00ff00ffu)|LANE_BYTE;
            if(expected&LANE_NOR)expected|=LM_RAM_TRANSIT<<16;
            if(lane_writer_origin_enabled())expected|=(LM_CPU_STORE|LM_RAM_TRANSIT)<<16;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-synthetic-odd-store left=%u target=%u next=%u\n",
                left==HELPER(egold_lane_mem_read)(addr-1,1),
                expected==HELPER(egold_lane_mem_read)(addr,1),
                next==HELPER(egold_lane_mem_read)(addr+1,1));
        }
    }else{
        HELPER(egold_lane_mem_write)(addr&~1,2,tag);
    }
    if(odd){
        static uint32_t counts[2];
        unsigned kind=external?0:1;
        uint32_t n=counts[kind];if(n<UINT32_MAX)n=++counts[kind];
        if(n&&(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-lane-odd-store ns=%" PRId64 " kind=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),kind,n);
    }
}
''')
edit("target/c166/translate.c",
     "        gen_helper_store_word(tcg_env, addr, value);\n        lane_store_mem(value,addr,false);",
     "        gen_helper_store_word(tcg_env, addr, value);\n        if(lane_on())gen_helper_egold_lane_store_word_footprint(tcg_env,addr,lane_tag(value));")
