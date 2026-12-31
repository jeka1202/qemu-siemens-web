#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in C166S instruction timing for two independently measured IRAM forms.

The public egold-dev unit/cpu-timing/test.c reports ADD Rn,Rm in
IRAM at 3 clocks (on-chip SRAM 2), MOV Rn,#data16 in IRAM and XBUS
RAM at 4 clocks (on-chip SRAM 2). Not a general flash-bus model.
Only charge when the complete instruction is in the mapped backing RAM.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,old,new):
    f=root/path;s=f.read_text()
    assert s.count(old)==1,(path,old,s.count(old))
    f.write_text(s.replace(old,new,1))
f=root/"target/c166/helper.h"
f.write_text(f.read_text()+"\nDEF_HELPER_3(egold_c166_fetch_ram_cycles, void, env, i32, i32)\n")
marker="#define MUL_STEPS 5"
edit("target/c166/op_helper.c",marker,r'''/* The measured two forms are distinct from external BUSCON wait states. */
void HELPER(egold_c166_fetch_ram_cycles)(CPUC166State *env,uint32_t pc,uint32_t kind) {
    if(strcmp(env->model->name,"c166s")||kind>1)return;
    unsigned width=kind==0?2:4;
    if(pc>=0x1000000-width)return;
    C166CPU *cpu=env_archcpu(env);
    RCU_READ_LOCK_GUARD();
    hwaddr off=0,len=width;
    MemoryRegion *mr=address_space_translate(&address_space_memory,pc,&off,&len,false,MEMTXATTRS_UNSPECIFIED);
    if(!mr||len<width||!memory_region_is_ram(mr))return;
    unsigned region=mr==&cpu->iram_backing?1:
        (cpu->xbus_ram&&mr==cpu->xbus_ram)?2:0;
    if(!region)return;
    unsigned extra=kind==0?(region==1?1:0):2;
    if(!extra)return;
    CPUState *cs=env_cpu(env);
    bool add=g_strcmp0(g_getenv("EGOLD_C166_FETCH_RAM_CYCLES"),"1")==0&&
        tcg_cflags_has(cs,CF_COUNT_CYCLES);
    if(add)cs->neg.cycle_count+=extra;
    static uint32_t counts[2][3][2];
    uint32_t *n=&counts[add][region][kind];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-c166-fetch-ram ns=%" PRId64 " region=%u kind=%u extra=%u charged=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),region,kind,extra,(unsigned)add,*n);
}

'''+marker)
path="target/c166/translate.c"
for marker,condition,kind in [
    ("static bool trans_ALU_rr(DisasContext *ctx, arg_ALU_rr *a) {","!a->byte&&a->op==ALU_ADD",0),
    ("static bool trans_MOV_ri(DisasContext *ctx, arg_MOV_ri *a) {","!a->byte&&a->r>=SHORT_GPR_BASE",1),
]:
    edit(path,marker,marker+f'''
    if(({condition})&&(g_strcmp0(g_getenv("EGOLD_C166_FETCH_RAM_OBSERVE"),"1")==0||
            g_strcmp0(g_getenv("EGOLD_C166_FETCH_RAM_CYCLES"),"1")==0))
        gen_helper_egold_c166_fetch_ram_cycles(tcg_env,tcg_constant_i32(ctx->pc),tcg_constant_i32({kind}));''')
