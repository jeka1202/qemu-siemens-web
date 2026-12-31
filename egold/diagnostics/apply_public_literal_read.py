#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe only reads of the one known public error literal.
No new guest reads, value dumps, addresses or code/stack traces. Compare
already loaded bytes to fixed literal internally and report aggregate
coverage with dynamic linear CFI mapping evidence.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"target/c166/helper.h";s=p.read_text()
p.write_text(s+"\nDEF_HELPER_3(egold_public_literal_read, void, i32, i32, i32)\n")
p=root/"target/c166/op_helper.c";s=p.read_text()
for include in ['#include "qemu/log.h"','#include "qemu/timer.h"',
                '#include "qemu/rcu.h"','#include "system/address-spaces.h"']:
    if include not in s:
        a='#include "qemu/osdep.h"'
        assert s.count(a)==1
        s=s.replace(a,a+"\n"+include,1)
s+=r'''
/* Fixed public literal only. The harness provides its unique file offset
 * after matching the authorized SHA. No arbitrary ranges or payload output. */
void HELPER(egold_public_literal_read)(uint32_t address,uint32_t width,uint32_t data)
{
    static bool initialized,enabled;
    static uint32_t target,coverage;
    static uint64_t counts[4];
    const char literal[]="Wrong Software";
    if(!initialized){
        initialized=true;
        const char *input=g_getenv("EGOLD_LITERAL_OFFSET");
        char *end=NULL;
        if(input&&*input&&g_strcmp0(g_getenv("EGOLD_LITERAL_TRACE"),"1")==0){
            uint64_t parsed=g_ascii_strtoull(input,&end,10);
            if(end&&!*end&&parsed<=0x800000-(sizeof(literal)-1)){
                target=parsed;enabled=true;
                qemu_log_mask(LOG_GUEST_ERROR,"egold-public-literal-ready\\n");
            }
        }
    }
    if(!enabled||(width!=1&&width!=2)||address>=0x1000000)return;
    uint32_t offset=address&0x7fffff;
    if(offset+width<=target||offset>=target+sizeof(literal)-1)return;
    bool mapped=true,matched=true,romd=true;
    uint32_t bits=0;
    {
        RCU_READ_LOCK_GUARD();
        for(unsigned n=0;n<width;n++){
            uint32_t at=offset+n;
            if(at<target||at>=target+sizeof(literal)-1)continue;
            hwaddr xlat=0,len=1;
            MemoryRegion *mr=address_space_translate(&address_space_memory,address+n,
                &xlat,&len,false,MEMTXATTRS_UNSPECIFIED);
            bool linear=mr&&g_str_has_prefix(memory_region_name(mr),"cfi-flash[")&&xlat==at;
            mapped&=linear;
            romd&=linear&&memory_region_is_romd(mr);
            bool equal=((data>>(8*n))&255)==(uint8_t)literal[at-target];
            matched&=equal;
            if(linear&&equal)bits|=1u<<(at-target);
        }
    }
    unsigned g=!mapped?0:!matched?1:!romd?2:3;
    uint32_t old=coverage;
    coverage|=bits;
    uint64_t count=++counts[g];
    if(count<=8||(count&(count-1))==0||coverage!=old)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal ns=%" PRId64 " group=%u count=%" PRIu64 " coverage=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),g,count,ctpop32(coverage));
}
'''
if '#include "qemu/bitops.h"' not in s:
    s=s.replace('#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/bitops.h"',1)
p.write_text(s)
p=root/"target/c166/translate.c";s=p.read_text()
def add(anchor, width):
    global s
    assert s.count(anchor)==1,(anchor,s.count(anchor))
    s=s.replace(anchor,anchor+f'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_TRACE"),"1")==0)
        gen_helper_egold_public_literal_read(addr,tcg_constant_i32({width}),value);''',1)
add("    tcg_gen_qemu_ld_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));","is_byte?1:2")
add("    gen_helper_load_word(value, tcg_env, addr);","2")
add("    gen_helper_load_direct_word(value, tcg_env, addr, tcg_constant_i32(ctx->next_pc));","2")
p.write_text(s)
