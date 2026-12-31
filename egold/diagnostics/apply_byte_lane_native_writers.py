#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Extend experimental byte-lane tracker to native PEC/stack/bit operations.

Still synthetic-only until verified: labels are abstract origins, not values.
Unknown sources are not treated as independent inputs. No guest changes.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,old,new):
    p=root/path;s=p.read_text()
    assert s.count(old)==1,(path,old,s.count(old))
    p.write_text(s.replace(old,new,1))
def after(path,a,b):edit(path,a,a+b)
h="target/c166/helper.h"
p=root/h
p.write_text(p.read_text()+"""
DEF_HELPER_2(egold_lane_bit_extract, i32, i32, i32)
DEF_HELPER_3(egold_lane_bit_deposit, i32, i32, i32, i32)
DEF_HELPER_2(egold_lane_bit_union, i32, i32, i32)
DEF_HELPER_1(egold_lane_bit_cond, void, i32)
""")
after("target/c166/cpu.h","void c166_cpu_restore_banks(CPUC166State *env);",r'''
/* Optional, read-only abstract provenance observer. */
bool egold_lane_native_enabled(void);
uint32_t egold_lane_native_read_tag(uint32_t addr,uint32_t width);
void egold_lane_native_write_tag(uint32_t addr,uint32_t width,uint32_t tag);
uint32_t egold_lane_native_increment_tag(uint32_t tag);
void egold_lane_native_push_psw(uint32_t addr);
void egold_lane_native_restore_psw(uint32_t addr);
void egold_lane_native_flags_unknown(void);
void egold_lane_native_reset(void);
void egold_lane_native_pec_check(uint32_t addr,uint32_t width,uint32_t tag);
''')
p=root/"target/c166/op_helper.c";s=p.read_text()
old="static GHashTable *lane_cells;"
assert s.count(old)==1
s=s.replace(old,old+r'''
typedef struct { unsigned flags[5]; } LaneSavedPsw;
static GHashTable *lane_psw;
''',1)
old="    if (!p) return;\n    if (!lane_cells) lane_cells=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,g_free);"
assert s.count(old)==1
s=s.replace(old,r'''    if (!p) return;
    if(lane_psw) {
        g_hash_table_remove(lane_psw,p);
        g_hash_table_remove(lane_psw,(void *)((uintptr_t)p-1));
    }
    if (!lane_cells) lane_cells=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,g_free);''',1)
s+=r'''
bool egold_lane_native_enabled(void)
{
    return g_strcmp0(g_getenv("EGOLD_BYTE_TAINT"),"1")==0;
}
uint32_t egold_lane_native_read_tag(uint32_t addr,uint32_t width)
{
    return egold_lane_native_enabled() ? HELPER(egold_lane_mem_read)(addr,width) : 0;
}
void egold_lane_native_write_tag(uint32_t addr,uint32_t width,uint32_t tag)
{
    if(egold_lane_native_enabled()) HELPER(egold_lane_mem_write)(addr,width,tag);
}
uint32_t egold_lane_native_increment_tag(uint32_t tag)
{
    return lane_union(tag)*257;
}
static uint8_t *lane_psw_key(uint32_t addr)
{
    hwaddr off=0,len=2;
    MemoryRegion *mr=address_space_translate(&address_space_memory,
        addr&C166_ADDR_MASK,&off,&len,false,MEMTXATTRS_UNSPECIFIED);
    if(!mr || len<2 || !memory_region_is_ram(mr) || memory_region_is_romd(mr))
        return NULL;
    return (uint8_t *)memory_region_get_ram_ptr(mr)+off;
}
void egold_lane_native_push_psw(uint32_t addr)
{
    if(!egold_lane_native_enabled())return;
    unsigned joined=0;
    for(unsigned i=0;i<5;i++)joined|=lane_flags[i];
    /* PSW flags reside in low byte, control portion is untracked. */
    egold_lane_native_write_tag(addr,2,joined|(LANE_UNKNOWN<<8));
    RCU_READ_LOCK_GUARD();
    uint8_t *key=lane_psw_key(addr);
    if(!key)return;
    if(!lane_psw)
        lane_psw=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,g_free);
    if(g_hash_table_size(lane_psw)>=4096)return;
    LaneSavedPsw *saved=g_new(LaneSavedPsw,1);
    memcpy(saved->flags,lane_flags,sizeof(lane_flags));
    g_hash_table_replace(lane_psw,key,saved);
}
void egold_lane_native_restore_psw(uint32_t addr)
{
    if(!egold_lane_native_enabled())return;
    RCU_READ_LOCK_GUARD();
    uint8_t *key=lane_psw_key(addr);
    LaneSavedPsw *saved=key&&lane_psw?g_hash_table_lookup(lane_psw,key):NULL;
    if(saved){
        memcpy(lane_flags,saved->flags,sizeof(lane_flags));
        g_hash_table_remove(lane_psw,key);
    }else{
        for(unsigned i=0;i<5;i++)lane_flags[i]=LANE_UNKNOWN;
    }
}
void egold_lane_native_flags_unknown(void)
{
    if(!egold_lane_native_enabled())return;
    for(unsigned i=0;i<5;i++)lane_flags[i]=LANE_UNKNOWN;
}
void egold_lane_native_reset(void)
{
    if(!egold_lane_native_enabled())return;
    if(lane_cells)g_hash_table_remove_all(lane_cells);
    lane_cell_count=0;
    if(lane_psw)g_hash_table_remove_all(lane_psw);
    memset(lane_flags,0,sizeof(lane_flags));
}
/* Test-only verification at the actual completed transfer, before any later IRQ. */
void egold_lane_native_pec_check(uint32_t addr,uint32_t width,uint32_t tag)
{
    if(g_strcmp0(g_getenv("EGOLD_LANE_PEC_VERIFY"),"1")!=0)return;
    uint32_t expected=width==1?((tag&255)|LANE_BYTE):(tag&0xffff);
    uint32_t got=egold_lane_native_read_tag(addr,width)&0xffff;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-lane-pec-check width=%u source=%u target=%u same=%u\n",
        width,lane_union(expected),lane_union(got),(unsigned)(expected==got));
}
uint32_t HELPER(egold_lane_bit_extract)(uint32_t x,uint32_t bit)
{
    return bit<16?(x>>(8*(bit/8)))&255:LANE_UNKNOWN;
}
uint32_t HELPER(egold_lane_bit_deposit)(uint32_t x,uint32_t y,uint32_t bit)
{
    /* Partial-byte writes retain other bits of that same byte's tag. */
    return bit<16?x|((y&255)<<(8*(bit/8))):LANE_UNKNOWN*257;
}
uint32_t HELPER(egold_lane_bit_union)(uint32_t a,uint32_t b)
{
    return lane_union(a|b);
}
void HELPER(egold_lane_bit_cond)(uint32_t tag)
{
    static uint32_t counts[256];
    unsigned sources=lane_union(tag);
    uint32_t *n=&counts[sources&255];
    if(*n<UINT32_MAX)++*n;
    if((*n&(*n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-lane-bit-cond ns=%" PRId64 " classes=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),sources&255,*n);
}
'''
p.write_text(s)
# Actual native data transfer, not a translated-instruction approximation.
p="hw/ifx16/pec/transfer.c"
after(p,"    uint32_t size = move->is_byte ? 1 : 2;",r'''
    bool observe=egold_lane_native_enabled();
    uint32_t source_ptr_tag=0,target_ptr_tag=0;
    if(observe){
        source_ptr_tag=egold_lane_native_read_tag(move->pointers,2);
        target_ptr_tag=egold_lane_native_read_tag(move->pointers+2,2);
    }
''')
edit(p,"        store_byte(target_addr, load_byte(source_addr));",r'''
        uint32_t tag=observe?egold_lane_native_read_tag(source_addr,1):0;
        store_byte(target_addr, load_byte(source_addr));
        if(observe){
            egold_lane_native_write_tag(target_addr,1,tag);
            egold_lane_native_pec_check(target_addr,1,tag);
        }''')
edit(p,"        store_operand(cpu, target_addr, load_operand(source_addr));",r'''
        uint32_t tag=observe?egold_lane_native_read_tag(source_addr,(source_addr&1)?1:2):0;
        store_operand(cpu, target_addr, load_operand(source_addr));
        if(observe) {
            /* Match native odd-word semantics, including high-byte write. */
            if((target_addr&1) && !c166_cpu_is_internal(cpu,target_addr) &&
               !c166_cpu_is_xbus_ram(cpu,target_addr))
            {
                egold_lane_native_write_tag(target_addr,1,tag>>8);
                egold_lane_native_pec_check(target_addr,1,tag>>8);
            }else{
                egold_lane_native_write_tag(target_addr&~1,2,tag);
                egold_lane_native_pec_check(target_addr&~1,2,tag);
            }
        }''')
edit(p,"""    if (move->increments_source)
        store_word(move->pointers, source + size);
    if (move->increments_target)
        store_word(move->pointers + 2, target + size);""",r'''    if (move->increments_source) {
        store_word(move->pointers, source + size);
        if(observe)egold_lane_native_write_tag(move->pointers,2,
            egold_lane_native_increment_tag(source_ptr_tag));
    }
    if (move->increments_target) {
        store_word(move->pointers + 2, target + size);
        if(observe)egold_lane_native_write_tag(move->pointers+2,2,
            egold_lane_native_increment_tag(target_ptr_tag));
    }''')
p="target/c166/interrupt.c"
after(p,"    cpu_stw_le_mmuidx_ra(env, env->stack_base | (sp & env->stack_mask), value, MMU_DATA_IDX, ra);",
      "\n    egold_lane_native_write_tag(env->stack_base | (sp & env->stack_mask),2,0x2020);")
after(p,"    push_word(env, c166_get_psw(env), ra);",
      "\n    egold_lane_native_push_psw(env->stack_base | (env->sp & env->stack_mask));")
edit(p,"    uint32_t psw = pop_word(env, ra);",
     "    uint32_t lane_psw_addr=env->stack_base | (env->sp & env->stack_mask);\n    uint32_t psw = pop_word(env, ra);")
after(p,"    c166_set_psw(env, psw);","\n    egold_lane_native_restore_psw(lane_psw_addr);")
after(p,"void c166_write_psw(CPUC166State *env, uint32_t value) {",
      "\n    egold_lane_native_flags_unknown();")
after("target/c166/cpu.c","    memset(env, 0, offsetof(CPUC166State, end_reset_fields));",
      "\n    egold_lane_native_reset();")
after("target/c166/op_helper.c","static void set_muldiv_flags(CPUC166State *env, uint32_t negative, uint32_t zero, bool is_overflow) {",
      "\n    egold_lane_native_flags_unknown();")
# Actual byte selected by bit extraction; bit deposit only taints changed byte.
p="target/c166/translate.c"
after(p,"    tcg_gen_extract_i32(value, word, bit, 1);",r'''
    if(lane_on()){
        TCGv_i32 tag=tcg_temp_new_i32();
        gen_helper_egold_lane_bit_extract(tag,lane_tag(word),tcg_constant_i32(bit));
        lane_bind(value,tag);
    }''')
after(p,"    tcg_gen_deposit_i32(result, word, value, bit, 1);",r'''
    if(lane_on()){
        TCGv_i32 tag=tcg_temp_new_i32();
        gen_helper_egold_lane_bit_deposit(tag,lane_tag(word),lane_tag(value),tcg_constant_i32(bit));
        lane_bind(result,tag);
    }''')
after(p,"static void jump_if_bit(DisasContext *ctx, DisasCondition condition, uint32_t target) {",
      "\n    if(lane_on())gen_helper_egold_lane_bit_cond(lane_tag(condition.value));")
after(p,"    set_flags(ctx, n, bit, zero, zero, tcg_constant_i32(1));",r'''
    if(lane_on()&&!ctx->is_psw_written&&!ctx->are_flags_held){
        lane_flag_tag(1|2,bit);
        gen_helper_egold_lane_flags(tcg_constant_i32(4|8|16),tcg_constant_i32(0));
    }''')
after(p,"    set_flags(ctx, n, any, v, both, tcg_constant_i32(1));",r'''
    if(lane_on()&&!ctx->is_psw_written&&!ctx->are_flags_held){
        TCGv_i32 label=tcg_temp_new_i32();
        gen_helper_egold_lane_bit_union(label,lane_tag(pair->source_value),lane_tag(pair->target_value));
        gen_helper_egold_lane_flags(tcg_constant_i32(1|2|4|8),label);
        gen_helper_egold_lane_flags(tcg_constant_i32(16),tcg_constant_i32(0));
    }''')
after(p,"    tcg_gen_xori_i32(value, pair.source_value, is_inverted);",
      "\n    if(lane_on())lane_bind(value,lane_tag(pair.source_value));")
after(p,"    combine(value, pair.target_value, pair.source_value);",r'''
    if(lane_on()){
        TCGv_i32 tag=tcg_temp_new_i32();
        gen_helper_egold_lane_bit_union(tag,lane_tag(pair.target_value),lane_tag(pair.source_value));
        lane_bind(value,tag);
    }''')
