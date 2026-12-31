#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe public output-enable fields of actually written LPSA/AFC controls.

The original boot writes the LPSA RAM and configuration, but no readback.
Distinguish inactive latches from enabled output paths. No table contents,
selector values, guest PC/address, raw register values or output changes.
Only complete ordinary word writes qualify; partial writes invalidate AFC
joint state until another complete write. CGU AFCEN bit5 from X400 p19.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("target/c166/helper.h","DEF_HELPER_3(egold_lpsa_sccu_observe, void, env, i32, i32)",
     "DEF_HELPER_3(egold_lpsa_sccu_observe, void, env, i32, i32)\nDEF_HELPER_4(egold_lpsa_afc_enable, void, env, i32, i32, i32)")
edit("target/c166/op_helper.c","#define MUL_STEPS 5",r'''
static void lpsa_afc_enable_count(unsigned cat){
    static uint32_t counts[16];
    uint32_t *n=&counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-lpsa-afc-enable ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
void HELPER(egold_lpsa_afc_enable)(CPUC166State *env,uint32_t address,uint32_t value,uint32_t byte){
    (void)env;
    uint32_t a=(address&C166_ADDR_MASK)&~1u;
    static uint64_t complete_lpsa_words;
    static bool afc_known,cgu_known,afc_enabled,cgu_enabled;
    if(a>=0xed80&&a<0xee00){
        if(!byte)complete_lpsa_words|=1ull<<((a-0xed80)/2);
        return;
    }
    if(a==0xed12){lpsa_afc_enable_count(6);return;}
    if(a==0xed10){
        if(byte){lpsa_afc_enable_count(7);return;}
        bool clock=value&1,outputs=value&0xf0;
        lpsa_afc_enable_count(clock?1:0);
        lpsa_afc_enable_count(outputs?3:2);
        if(clock&&outputs)lpsa_afc_enable_count(4);
        if(complete_lpsa_words==UINT64_MAX)lpsa_afc_enable_count(5);
        return;
    }
    if(a==0xef0a){
        if(byte){afc_known=false;lpsa_afc_enable_count(15);return;}
        afc_known=true;afc_enabled=(value&0x8000)!=0;
        lpsa_afc_enable_count(afc_enabled?9:8);
        lpsa_afc_enable_count((value&15)?11:10);
    }else if(a==0xefd0){
        if(byte){cgu_known=false;lpsa_afc_enable_count(15);return;}
        cgu_known=true;cgu_enabled=(value&0x20)!=0;
        lpsa_afc_enable_count(cgu_enabled?13:12);
    }else return;
    if(afc_known&&cgu_known&&afc_enabled&&cgu_enabled)lpsa_afc_enable_count(14);
}
#define MUL_STEPS 5''')
edit("target/c166/translate.c","static void observe_lpsa_sccu(TCGv_i32 addr,bool is_write){",r'''
static void observe_lpsa_afc_enable(TCGv_i32 addr,TCGv_i32 value,bool is_byte){
    if(g_strcmp0(g_getenv("EGOLD_LPSA_AFC_ENABLE_OBSERVE"),"1")!=0)return;
    TCGv_i32 region=tcg_temp_new_i32();
    TCGLabel *hit=gen_new_label(),*skip=gen_new_label();
    tcg_gen_andi_i32(region,addr,0xffff00);
    tcg_gen_brcondi_i32(TCG_COND_EQ,region,0xed00,hit);
    tcg_gen_brcondi_i32(TCG_COND_NE,region,0xef00,skip);
    gen_set_label(hit);
    gen_helper_egold_lpsa_afc_enable(tcg_env,addr,value,tcg_constant_i32(is_byte));
    gen_set_label(skip);
}
static void observe_lpsa_sccu(TCGv_i32 addr,bool is_write){''')
edit("target/c166/translate.c","    observe_lpsa_sccu(addr,true);",
     "    observe_lpsa_sccu(addr,true);\n    observe_lpsa_afc_enable(addr,value,is_byte);")
