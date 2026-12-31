#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe unmodeled TPU control-window ordinary MCU access classes.

The exact PMB7850 offset map is not the generic 16-bit TPU.cfg map.
These bins are only fixed public hardware windows; no RF register names,
guest data, PC, mappings, ADC values or behavioral changes.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def patch(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
patch("target/c166/helper.h",
      "DEF_HELPER_4(egold_xram_access, void, env, i32, i32, i32)",
      "DEF_HELPER_4(egold_xram_access, void, env, i32, i32, i32)\nDEF_HELPER_3(egold_tpu_control_gap, void, env, i32, i32)")
patch("target/c166/op_helper.c","#define MUL_STEPS 5",r'''
void HELPER(egold_tpu_control_gap)(CPUC166State *env,uint32_t address,uint32_t write)
{
    (void)env;
    uint32_t a=address&C166_ADDR_MASK;
    unsigned group;
    if(a>=0xe00a&&a<0xe010)group=0;
    else if(a>=0xe010&&a<0xe018)group=1;
    else if(a>=0xe018&&a<0xe020)group=2;
    else if(a>=0xe04a&&a<0xe054)group=3;
    else if(a>=0xe054&&a<0xe060)group=4;
    else if(a>=0xe062&&a<0xe080)group=5;
    else return;
    static uint32_t counts[6][2];
    uint32_t *n=&counts[group][!!write];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-tpu-control-gap ns=%" PRId64 " group=%u write=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,!!write,*n);
}
#define MUL_STEPS 5''')
patch("target/c166/translate.c","static void observe_xram_access(TCGv_i32 addr, bool is_byte, bool is_write) {",r'''
static void observe_tpu_control_gap(TCGv_i32 addr,bool is_write) {
    if(g_strcmp0(g_getenv("EGOLD_TPU_CONTROL_GAP"),"1")!=0)return;
    TCGv_i32 region=tcg_temp_new_i32();
    TCGLabel *skip=gen_new_label();
    tcg_gen_andi_i32(region,addr,0xffff80);
    tcg_gen_brcondi_i32(TCG_COND_NE,region,0xe000,skip);
    gen_helper_egold_tpu_control_gap(tcg_env,addr,tcg_constant_i32(is_write));
    gen_set_label(skip);
}
static void observe_xram_access(TCGv_i32 addr, bool is_byte, bool is_write) {''')
patch("target/c166/translate.c","    observe_xram_access(addr, is_byte, false);",
      "    observe_xram_access(addr, is_byte, false);\n    observe_tpu_control_gap(addr,false);")
patch("target/c166/translate.c","    observe_xram_access(addr, is_byte, true);",
      "    observe_xram_access(addr, is_byte, true);\n    observe_tpu_control_gap(addr,true);")
