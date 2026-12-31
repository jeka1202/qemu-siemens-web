#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exact PMB7850 AFCVAL register latch, optional mapping and ordinary access observer.

Source: egold-dev lib/gen/pmb7850_regs.h (EF0A, 15-bit PNM value,
enable bit 15); Panasonic EB-X400 service p.25 documents standard
11-bit PNM. Related upstream ifx-afc retains guest-written value.
This implements only configuration/readback, not VCXO, RF or ADC
feedback. Cold reset zero is an explicit conventional-model hypothesis.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path
    s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
mod=root/"hw/ifx16/afc/pmb7850_afc.c"
mod.parent.mkdir(parents=True,exist_ok=True)
mod.write_text(r'''/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"

#define TYPE_PMB7850_AFC "pmb7850-afc"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Afc, PMB7850_AFC)
struct Pmb7850Afc {
    Ifx16Module parent_obj;
    uint16_t value;
};
static const DebugReg registers[]={{"AFCVAL",0,NULL,0}};
static const DebugRegs regs={.regs=registers,.count=ARRAY_SIZE(registers),
    .reg_size=2,.addr_digits=4};
static uint32_t afc_read(Ifx16Module *m,uint32_t offset){
    return offset==0?PMB7850_AFC(m)->value:0;
}
static void afc_write(Ifx16Module *m,uint32_t offset,uint32_t value){
    if(offset==0)PMB7850_AFC(m)->value=(uint16_t)value;
}
static void afc_reset(Object *obj,ResetType type){PMB7850_AFC(obj)->value=0;}
static void afc_class_init(ObjectClass *oc,const void *unused){
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->read=afc_read;mc->write=afc_write;
    RESETTABLE_CLASS(oc)->phases.hold=afc_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_AFC,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Afc),.class_init=afc_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
''')
edit("hw/ifx16/meson.build","  'tpu/pmb7850_tpu.c',",
     "  'tpu/pmb7850_tpu.c', 'afc/pmb7850_afc.c',")
edit("hw/ifx16/soc/chips.c","static const C166ChipModule pmb7850_modules[] = {",
     '''static const C166ChipMmio pmb7850_afc_mmio[]={{0,0xEF0A}};
static const C166ChipModule pmb7850_modules[] = {
    {"AFC","pmb7850-afc","",pmb7850_afc_mmio,ARRAY_SIZE(pmb7850_afc_mmio),NULL,0},''')
# No region at all unless enabled; baseline keeps exact original mapping.
edit("hw/ifx16/soc/soc.c","        for (size_t j = 0; j < module->mmio_count; j++) {",
     '''        for (size_t j = 0; j < module->mmio_count; j++) {
            if(g_strcmp0(module->name,"AFC")==0&&
               g_strcmp0(g_getenv("EGOLD_AFC_LATCH"),"1")!=0)continue;''')
edit("target/c166/helper.h",
     "DEF_HELPER_3(egold_tpu_control_gap, void, env, i32, i32)",
     "DEF_HELPER_3(egold_tpu_control_gap, void, env, i32, i32)\nDEF_HELPER_2(egold_afc_observe, void, env, i32)")
edit("target/c166/op_helper.c","#define MUL_STEPS 5",r'''
void HELPER(egold_afc_observe)(CPUC166State *env,uint32_t write){
    (void)env;
    static uint32_t counts[3];
    static bool written;
    if(write)written=true;
    unsigned cats[2]={write?1:0,2};
    for(unsigned i=0;i<1+(!write&&written);i++){
        unsigned cat=cats[i];uint32_t *n=&counts[cat];
        if(*n<UINT32_MAX)++*n;
        if((*n&(*n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-afc-access ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,*n);
    }
}
#define MUL_STEPS 5''')
edit("target/c166/translate.c","static void observe_tpu_control_gap(TCGv_i32 addr,bool is_write) {",r'''
static void observe_afc_access(TCGv_i32 addr,bool is_write){
    if(g_strcmp0(g_getenv("EGOLD_AFC_OBSERVE"),"1")!=0)return;
    TCGv_i32 word=tcg_temp_new_i32();TCGLabel *skip=gen_new_label();
    tcg_gen_andi_i32(word,addr,0xfffffe);
    tcg_gen_brcondi_i32(TCG_COND_NE,word,0xef0a,skip);
    gen_helper_egold_afc_observe(tcg_env,tcg_constant_i32(is_write));
    gen_set_label(skip);
}
static void observe_tpu_control_gap(TCGv_i32 addr,bool is_write) {''')
edit("target/c166/translate.c","    observe_tpu_control_gap(addr,false);",
     "    observe_tpu_control_gap(addr,false);\n    observe_afc_access(addr,false);")
edit("target/c166/translate.c","    observe_tpu_control_gap(addr,true);",
     "    observe_tpu_control_gap(addr,true);\n    observe_afc_access(addr,true);")
