#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional, narrowly scoped measured BUSCON data-read cycle candidate.
Only aligned ordinary word reads of actually mapped external RAM in
unambiguous active CS2, 16-bit demultiplexed mode and no READY input.
No flash fetches, writes, page-mode extension guesses, or firmware changes.
"""
import argparse
from pathlib import Path

def apply(root):
    def edit(path,old,new):
        p=root/path;s=p.read_text()
        assert s.count(old)==1,(path,old,s.count(old))
        p.write_text(s.replace(old,new,1))
    path="hw/ifx16/ebu/ebu.c"
    marker="static int find_window(uint32_t offset) {"
    edit(path,marker,r'''/* Experimental cost for the documented slow external RAM word read.
 * Restrict to a single unambiguous window; the caller checks real RAM mapping.
 * This is a partial model based on public C166S bus measurements. */
unsigned egold_ebu_cs2_word_read_cycles(Object *soc, uint32_t addr);
unsigned egold_ebu_cs2_word_read_cycles(Object *soc, uint32_t addr) {
    if(!soc)return 0;
    Object *obj=object_resolve_path_component(soc,"EBU");
    if(!obj||!object_dynamic_cast(obj,TYPE_C166_EBU))return 0;
    C166Ebu *p=C166_EBU(obj);
    int hits=0;
    for(int i=1;i<EBU_WINDOW_COUNT;i++){
        EbuWindow *w=&p->windows[i];
        if(!(w->buscon&EBU_BUSCON0_BUSACT))continue;
        uint64_t size=MIN(EBU_MIN_WINDOW_SIZE << (w->addrsel&EBU_ADDRSEL1__RGSZ),EBU_BUS_SIZE);
        uint64_t base=((uint64_t)(w->addrsel&EBU_ADDRSEL1__RGSAD)<<8)&~(size-1);
        if(addr>=base&&addr+1<base+size)hits|=1<<i;
    }
    if(hits!=(1<<2))return 0;
    uint16_t c=p->windows[2].buscon;
    if((c&EBU_BUSCON0_BTYP)!=EBU_BUSCON0_BTYP_DEMUX_16BIT||
       (c&EBU_BUSCON0_RDYEN)||!p->windows[2].device_size)return 0;
    return 2+15-((c&EBU_BUSCON0_MCTC)>>EBU_BUSCON0_MCTC_SHIFT)
        +!(c&EBU_BUSCON0_MTTC)+!!(c&EBU_BUSCON0_ALECTL);
}

'''+marker)
    p=root/"target/c166/helper.h";s=p.read_text()
    p.write_text(s+"\nDEF_HELPER_2(egold_ebu_cs2_word_read, void, env, i32)\n")
    path="target/c166/op_helper.c"
    marker='#include "qemu/main-loop.h"'
    edit(path,marker,marker+'\n#include "exec/translation-block.h"\n#include "system/address-spaces.h"\n#include "system/memory.h"\n#include "qemu/rcu.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"')
    marker="#define MUL_STEPS 5"
    edit(path,marker,r'''unsigned egold_ebu_cs2_word_read_cycles(Object *soc, uint32_t addr);
void HELPER(egold_ebu_cs2_word_read)(CPUC166State *env,uint32_t addr) {
    if(addr&1||addr>=0x1000000)return;
    C166CPU *cpu=env_archcpu(env);
    if(c166_cpu_is_internal(cpu,addr)||c166_cpu_is_xbus_ram(cpu,addr))return;
    RCU_READ_LOCK_GUARD();
    hwaddr off=0,len=2;
    MemoryRegion *mr=address_space_translate(&address_space_memory,addr,&off,&len,false,MEMTXATTRS_UNSPECIFIED);
    if(!mr||len<2||!memory_region_is_ram(mr)||memory_region_is_romd(mr))return;
    BQL_LOCK_GUARD();
    unsigned n=egold_ebu_cs2_word_read_cycles(OBJECT(cpu)->parent,addr);
    if(n<2||n>19)return;
    CPUState *cs=env_cpu(env);
    bool add=g_strcmp0(g_getenv("EGOLD_EBU_CS2_READ_CYCLES"),"1")==0&&
        env->model->has_state_times&&tcg_cflags_has(cs,CF_COUNT_CYCLES);
    if(add)cs->neg.cycle_count+=n;
    static uint32_t counts[2][20];
    uint32_t *count=&counts[add][n];
    if(*count<UINT32_MAX)++*count;
    if((*count&(*count-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-ebu-cs2-read ns=%" PRId64 " clocks=%u charged=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),n,(unsigned)add,*count);
}

'''+marker)
    path="target/c166/translate.c"
    marker="    tcg_gen_qemu_ld_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));"
    edit(path,marker,marker+'''
    if(!is_byte&&(g_strcmp0(g_getenv("EGOLD_EBU_CS2_READ_OBSERVE"),"1")==0||
                  g_strcmp0(g_getenv("EGOLD_EBU_CS2_READ_CYCLES"),"1")==0))
        gen_helper_egold_ebu_cs2_word_read(tcg_env,addr);''')

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
