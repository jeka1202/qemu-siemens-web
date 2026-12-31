#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe whether documented PMB7850 GEA checksum interface is exercised.

Only fixed public control/CRC/data-register access categories; no payload,
key/identity slots, register values, addresses, PC, cipher or check bypass.
CTRL word writes classify enable bits CRC_CTRL/CIPH_CTRL only.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("target/c166/helper.h","DEF_HELPER_4(egold_lpsa_afc_enable, void, env, i32, i32, i32)",
     "DEF_HELPER_4(egold_lpsa_afc_enable, void, env, i32, i32, i32)\nDEF_HELPER_5(egold_gea_crc_observe, void, env, i32, i32, i32, i32)")
edit("target/c166/op_helper.c","#define MUL_STEPS 5",r'''
static void gea_crc_count(unsigned cat){
    static uint32_t counts[17];
    uint32_t *n=&counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-gea-crc ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
void HELPER(egold_gea_crc_observe)(CPUC166State *env,uint32_t address,uint32_t value,uint32_t write,uint32_t byte){
    (void)env;
    uint32_t a=(address&C166_ADDR_MASK)&~1u;
    unsigned group;
    switch(a){
    case 0xec50:group=0;break;
    case 0xec52:group=1;break;
    case 0xec54:group=2;break;
    case 0xec56:case 0xec58:group=3;break;
    case 0xec5e:case 0xec60:group=4;break;
    default:return;
    }
    gea_crc_count(group*2+!!write);
    if(group==0&&write){
        if(byte){gea_crc_count(14);return;}
        unsigned mode=(value>>3)&3;
        gea_crc_count(10+mode);
        if(value&1)gea_crc_count(15);
        if(value&2)gea_crc_count(16);
    }
}
#define MUL_STEPS 5''')
edit("target/c166/translate.c","static void observe_lpsa_afc_enable(TCGv_i32 addr,TCGv_i32 value,bool is_byte){",r'''
static void observe_gea_crc(TCGv_i32 addr,TCGv_i32 value,bool is_write,bool is_byte){
    if(g_strcmp0(g_getenv("EGOLD_GEA_CRC_OBSERVE"),"1")!=0)return;
    TCGv_i32 region=tcg_temp_new_i32();TCGLabel *skip=gen_new_label();
    tcg_gen_andi_i32(region,addr,0xffff80);
    tcg_gen_brcondi_i32(TCG_COND_NE,region,0xec00,skip);
    gen_helper_egold_gea_crc_observe(tcg_env,addr,value,tcg_constant_i32(is_write),tcg_constant_i32(is_byte));
    gen_set_label(skip);
}
static void observe_lpsa_afc_enable(TCGv_i32 addr,TCGv_i32 value,bool is_byte){''')
edit("target/c166/translate.c","    observe_lpsa_sccu(addr,false);",
     "    observe_lpsa_sccu(addr,false);\n    observe_gea_crc(addr,tcg_constant_i32(0),false,is_byte);")
edit("target/c166/translate.c","    observe_lpsa_afc_enable(addr,value,is_byte);",
     "    observe_lpsa_afc_enable(addr,value,is_byte);\n    observe_gea_crc(addr,value,true,is_byte);")
