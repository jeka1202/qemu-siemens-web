#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exact PMB7850 LPSA storage and SCCU reference-input configuration.

Source egold-dev lib/gen/pmb7850_regs.h: LPSA ED10/ED12, ED80..EDFF
64x16 RAM and LPACON enable mask; SCCU REFINL EF90, 13-bit. This
does not model routing, oscillator calibration, sleep state, or REFL.
Only map each configuration block if its own option is enabled.
Observe read-after-write to the same ordinary public storage slot.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p=root/"hw/ifx16/diag_storage/pmb7850_lpsa.c"
p.parent.mkdir(parents=True,exist_ok=True)
p.write_text(r'''/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_LPSA "pmb7850-lpsa"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Lpsa, PMB7850_LPSA)
struct Pmb7850Lpsa { Ifx16Module parent_obj; uint16_t con,select,ram[64]; };
static const DebugReg registers[]={
    {"LPACON",0x10,NULL,0},{"LPASEL",0x12,NULL,0},{"RAM",0x80,NULL,0}};
static const DebugRegs regs={.regs=registers,.count=ARRAY_SIZE(registers),.reg_size=2,.addr_digits=4};
static Ifx16Window lpsa_window(uint32_t offset){
    if(offset==0x80)return (Ifx16Window){g_strdup("pmb7850-lpsa.ram"),0x80};
    return (Ifx16Window){g_strdup_printf("pmb7850-lpsa.%04x",offset),2};
}
static uint32_t lpsa_read(Ifx16Module *m,uint32_t offset){
    Pmb7850Lpsa *s=PMB7850_LPSA(m);
    if(offset==0x10)return s->con;
    if(offset==0x12)return s->select;
    if(offset>=0x80&&offset<0x100)return s->ram[(offset-0x80)/2];
    return 0;
}
static void lpsa_write(Ifx16Module *m,uint32_t offset,uint32_t value){
    Pmb7850Lpsa *s=PMB7850_LPSA(m);
    if(offset==0x10)s->con=value&0xf1;
    else if(offset==0x12)s->select=value;
    else if(offset>=0x80&&offset<0x100)s->ram[(offset-0x80)/2]=value;
}
static void lpsa_reset(Object *obj,ResetType type){
    Pmb7850Lpsa *s=PMB7850_LPSA(obj);
    s->con=s->select=0;memset(s->ram,0,sizeof(s->ram));
}
static void lpsa_class_init(ObjectClass *oc,const void *unused){
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->get_window=lpsa_window;mc->read=lpsa_read;mc->write=lpsa_write;
    RESETTABLE_CLASS(oc)->phases.hold=lpsa_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_LPSA,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Lpsa),.class_init=lpsa_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
''')
p=root/"hw/ifx16/diag_storage/pmb7850_sccu_ref.c"
p.write_text(r'''/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_SCCU_REF "pmb7850-sccu-ref"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850SccuRef, PMB7850_SCCU_REF)
struct Pmb7850SccuRef { Ifx16Module parent_obj; uint16_t refin; };
static const DebugReg registers[]={{"REFINL",0,NULL,0}};
static const DebugRegs regs={.regs=registers,.count=ARRAY_SIZE(registers),.reg_size=2,.addr_digits=4};
static uint32_t refin_read(Ifx16Module *m,uint32_t offset){
    return offset==0?PMB7850_SCCU_REF(m)->refin:0;
}
static void refin_write(Ifx16Module *m,uint32_t offset,uint32_t value){
    if(offset==0)PMB7850_SCCU_REF(m)->refin=value&0x1fff;
}
static void refin_reset(Object *obj,ResetType type){PMB7850_SCCU_REF(obj)->refin=0;}
static void refin_class_init(ObjectClass *oc,const void *unused){
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->read=refin_read;mc->write=refin_write;
    RESETTABLE_CLASS(oc)->phases.hold=refin_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_SCCU_REF,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850SccuRef),.class_init=refin_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
''')
edit("hw/ifx16/meson.build","'afc/pmb7850_afc.c',",
     "'afc/pmb7850_afc.c', 'diag_storage/pmb7850_lpsa.c', 'diag_storage/pmb7850_sccu_ref.c',")
edit("hw/ifx16/soc/chips.c","static const C166ChipModule pmb7850_modules[] = {",
     '''static const C166ChipMmio pmb7850_lpsa_mmio[]={{0x10,0xED10},{0x12,0xED12},{0x80,0xED80}};
static const C166ChipMmio pmb7850_sccu_ref_mmio[]={{0,0xEF90}};
static const C166ChipModule pmb7850_modules[] = {
    {"LPSA","pmb7850-lpsa","",pmb7850_lpsa_mmio,ARRAY_SIZE(pmb7850_lpsa_mmio),NULL,0},
    {"SCCU-REF","pmb7850-sccu-ref","",pmb7850_sccu_ref_mmio,ARRAY_SIZE(pmb7850_sccu_ref_mmio),NULL,0},''')
edit("hw/ifx16/soc/soc.c",'''            if(g_strcmp0(module->name,"AFC")==0&&
               g_strcmp0(g_getenv("EGOLD_AFC_LATCH"),"1")!=0)continue;''',
     '''            if((g_strcmp0(module->name,"AFC")==0&&g_strcmp0(g_getenv("EGOLD_AFC_LATCH"),"1")!=0)||
               (g_strcmp0(module->name,"LPSA")==0&&g_strcmp0(g_getenv("EGOLD_LPSA_STORAGE"),"1")!=0)||
               (g_strcmp0(module->name,"SCCU-REF")==0&&g_strcmp0(g_getenv("EGOLD_SCCU_REFIN_STORAGE"),"1")!=0))continue;''')
edit("target/c166/helper.h","DEF_HELPER_2(egold_afc_observe, void, env, i32)",
     "DEF_HELPER_2(egold_afc_observe, void, env, i32)\nDEF_HELPER_3(egold_lpsa_sccu_observe, void, env, i32, i32)")
edit("target/c166/op_helper.c","#define MUL_STEPS 5",r'''
static void lpsa_sccu_count(unsigned cat){
    static uint32_t counts[11];
    uint32_t *n=&counts[cat];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-lpsa-sccu ns=%" PRId64 " category=%u count=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
}
void HELPER(egold_lpsa_sccu_observe)(CPUC166State *env,uint32_t address,uint32_t write){
    (void)env;
    uint32_t a=(address&C166_ADDR_MASK)&~1u;
    static bool config_written[2],refin_written;
    static uint64_t ram_written;
    if(a==0xed10||a==0xed12){
        unsigned i=(a-0xed10)/2;
        if(write)config_written[i]=true;
        lpsa_sccu_count(write?1:0);
        if(!write&&config_written[i])lpsa_sccu_count(2);
    }else if(a>=0xed80&&a<0xee00){
        uint64_t bit=1ull<<((a-0xed80)/2);
        if(write)ram_written|=bit;
        lpsa_sccu_count(write?4:3);
        if(!write&&(ram_written&bit))lpsa_sccu_count(5);
    }else if(a==0xef90){
        if(write)refin_written=true;
        lpsa_sccu_count(write?7:6);
        if(!write&&refin_written)lpsa_sccu_count(8);
    }else if(a==0xefa4)lpsa_sccu_count(write?10:9);
}
#define MUL_STEPS 5''')
edit("target/c166/translate.c","static void observe_afc_access(TCGv_i32 addr,bool is_write){",r'''
static void observe_lpsa_sccu(TCGv_i32 addr,bool is_write){
    if(g_strcmp0(g_getenv("EGOLD_LPSA_SCCU_OBSERVE"),"1")!=0)return;
    TCGv_i32 region=tcg_temp_new_i32();
    TCGLabel *hit=gen_new_label(),*skip=gen_new_label();
    tcg_gen_andi_i32(region,addr,0xffff00);
    tcg_gen_brcondi_i32(TCG_COND_EQ,region,0xed00,hit);
    tcg_gen_brcondi_i32(TCG_COND_NE,region,0xef00,skip);
    gen_set_label(hit);
    gen_helper_egold_lpsa_sccu_observe(tcg_env,addr,tcg_constant_i32(is_write));
    gen_set_label(skip);
}
static void observe_afc_access(TCGv_i32 addr,bool is_write){''')
edit("target/c166/translate.c","    observe_afc_access(addr,false);",
     "    observe_afc_access(addr,false);\n    observe_lpsa_sccu(addr,false);")
edit("target/c166/translate.c","    observe_afc_access(addr,true);",
     "    observe_afc_access(addr,true);\n    observe_lpsa_sccu(addr,true);")
