#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experimental independent byte-lane data provenance for translated C166.

No guest bytes, addresses, instruction encodings, branch outcomes, identifiers
or protection content are emitted. Sidecar tags use actual resolved RAM backing
bytes and TCG operand temporaries, not instruction proximity. Initially a
synthetic fixture only: missing implicit CPU/DMA writers, interrupts, bit/MAC
and special-register paths prevent interpreting this as complete taint.
"""
from pathlib import Path
import sys

root = Path(sys.argv[1])
# Probe only the documented native CFI read-array flag, not any command
# operand, contents, protected data or chip identity.
p = root / "hw/block/cfi-flash/cfi-flash.c"
p.write_text(p.read_text()+r'''
int egold_cfi_observed_array_mode(const MemoryRegion *mr)
{
    Object *owner=memory_region_owner(mr);
    if(!owner || !object_dynamic_cast(owner,TYPE_CFI_FLASH))return -1;
    CFIFlashState *flash=CFI_FLASH(owner);
    for(uint32_t i=0;i<flash->parts_n;i++) {
        CFIFlashPart *part=flash->parts[i];
        if(&part->mem==mr)return part->read_array?1:0;
    }
    return -1;
}
''')
p = root / "target/c166/helper.h"
p.write_text(p.read_text()+"""
DEF_HELPER_3(egold_lane_reg_read, i32, ptr, i32, i32)
DEF_HELPER_4(egold_lane_reg_write, void, ptr, i32, i32, i32)
DEF_HELPER_2(egold_lane_mem_read, i32, i32, i32)
DEF_HELPER_3(egold_lane_mem_write, void, i32, i32, i32)
DEF_HELPER_3(egold_lane_alu, i32, i32, i32, i32)
DEF_HELPER_2(egold_lane_extend, i32, i32, i32)
DEF_HELPER_2(egold_lane_flags, void, i32, i32)
DEF_HELPER_1(egold_lane_cond, void, i32)
""")
p = root / "target/c166/op_helper.c"
s = p.read_text()
s += r'''
/* Each byte lane holds a set of source classes. Never store payloads.
 * Byte provenance is orthogonal to source class. */
int egold_cfi_observed_array_mode(const MemoryRegion *mr);
enum { LANE_NOR=1, LANE_RAM=2, LANE_MMIO=4, LANE_IDCHIP=8,
       LANE_DSP=16, LANE_UNKNOWN=32, LANE_BYTE=64, LANE_NOR_NONARRAY=128 };
enum { LANE_N=1, LANE_Z=2, LANE_V=4, LANE_C=8, LANE_E=16 };
static GHashTable *lane_cells;
static unsigned lane_cells_high_water,lane_cells_dropped;
static unsigned lane_flags[5] = {
    LANE_UNKNOWN, LANE_UNKNOWN, LANE_UNKNOWN, LANE_UNKNOWN, LANE_UNKNOWN
};
/* Sparse host-backing pages: 4 MiB of tagged bytes needs about 4.5 MiB
 * of tag/validity storage, rather than a separate hash entry per byte. */
#define LANE_PAGE_BYTES 256u
#define LANE_PAGE_LIMIT 16384u
typedef struct { uint8_t tags[LANE_PAGE_BYTES],valid[LANE_PAGE_BYTES/8]; } LaneBytePage;
static unsigned lane_cell_count;
static gpointer lane_page_key(const void *p)
{
    return (gpointer)((uintptr_t)p&~(uintptr_t)(LANE_PAGE_BYTES-1));
}
static unsigned lane_get(const void *p)
{
    if (!p || !lane_cells) return LANE_RAM;
    LaneBytePage *page=g_hash_table_lookup(lane_cells,lane_page_key(p));
    unsigned offset=(uintptr_t)p&(LANE_PAGE_BYTES-1);
    if(page && (page->valid[offset/8]&(1u<<(offset%8))))
        return page->tags[offset];
    return LANE_RAM|(lane_cells_dropped?LANE_UNKNOWN:0);
}
static void lane_put(void *p,unsigned tag)
{
    if (!p) return;
    if (!lane_cells) lane_cells=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,g_free);
    gpointer key=lane_page_key(p);
    LaneBytePage *page=g_hash_table_lookup(lane_cells,key);
    if(!page){
        if(g_hash_table_size(lane_cells)>=LANE_PAGE_LIMIT){
            if(lane_cells_dropped<UINT_MAX)lane_cells_dropped++;
            return;
        }
        page=g_new0(LaneBytePage,1);
        g_hash_table_insert(lane_cells,key,page);
    }
    unsigned offset=(uintptr_t)p&(LANE_PAGE_BYTES-1);
    unsigned bit=1u<<(offset%8);
    if(!(page->valid[offset/8]&bit)){
        page->valid[offset/8]|=bit;
        lane_cell_count++;
        lane_cells_high_water=MAX(lane_cells_high_water,lane_cell_count);
    }
    page->tags[offset]=tag&255;
}
static unsigned lane_union(unsigned packed)
{
    return (packed | (packed >> 8)) & 255;
}
uint32_t HELPER(egold_lane_reg_read)(void *bank, uint32_t n, uint32_t byte)
{
    if (!bank || n>=16) return LANE_UNKNOWN*257;
    uint8_t *p=(uint8_t *)bank+(byte?n:n*2);
    return byte ? lane_get(p)|LANE_BYTE : lane_get(p)|(lane_get(p+1)<<8);
}
void HELPER(egold_lane_reg_write)(void *bank, uint32_t n, uint32_t byte, uint32_t tag)
{
    if (!bank || n>=16) return;
    uint8_t *p=(uint8_t *)bank+(byte?n:n*2);
    lane_put(p,tag|(byte?LANE_BYTE:0));
    if (!byte) lane_put(p+1,tag>>8);
}
uint32_t HELPER(egold_lane_mem_read)(uint32_t addr, uint32_t width)
{
    unsigned packed=0;
    RCU_READ_LOCK_GUARD();
    for (unsigned n=0;n<width && n<2;n++) {
        hwaddr off=0,len=1;
        MemoryRegion *mr=address_space_translate(&address_space_memory,
            (addr+n)&C166_ADDR_MASK,&off,&len,false,MEMTXATTRS_UNSPECIFIED);
        unsigned tag=LANE_UNKNOWN;
        if (mr) {
            if (egold_dsp_startup_origin(mr,off) ||
                egold_dsp_response_origin(mr,off)) tag=LANE_DSP;
            else if (g_strcmp0(memory_region_name(mr),"SCU.IDCHIP")==0) tag=LANE_IDCHIP;
            else if (g_str_has_prefix(memory_region_name(mr),"cfi-flash[")) {
                int mode=egold_cfi_observed_array_mode(mr);
                tag=LANE_NOR|(mode==0?LANE_NOR_NONARRAY:mode<0?LANE_UNKNOWN:0);
            }
            else if (memory_region_is_ram(mr) && !memory_region_is_romd(mr))
                tag=lane_get((uint8_t *)memory_region_get_ram_ptr(mr)+off);
            else tag=LANE_MMIO;
        }
        if (width==1) tag|=LANE_BYTE;
        packed|=(tag&255)<<(8*n);
    }
    return packed;
}
void HELPER(egold_lane_mem_write)(uint32_t addr,uint32_t width,uint32_t tag)
{
    RCU_READ_LOCK_GUARD();
    for (unsigned n=0;n<width && n<2;n++) {
        hwaddr off=0,len=1;
        MemoryRegion *mr=address_space_translate(&address_space_memory,
            (addr+n)&C166_ADDR_MASK,&off,&len,true,MEMTXATTRS_UNSPECIFIED);
        if(mr && memory_region_is_ram(mr) && !memory_region_is_romd(mr))
            lane_put((uint8_t *)memory_region_get_ram_ptr(mr)+off,
                (tag>>(8*n))|(width==1?LANE_BYTE:0));
    }
}
uint32_t HELPER(egold_lane_alu)(uint32_t a,uint32_t b,uint32_t mode)
{
    unsigned tag=lane_union(a|b);
    if(mode&1) tag|=LANE_BYTE;
    /* Carry-chain arithmetic also consumes previous flags. */
    if(mode&2) tag|=lane_flags[3]|lane_flags[1];
    return (mode&1)?tag:tag*257;
}
uint32_t HELPER(egold_lane_extend)(uint32_t a,uint32_t sign)
{
    unsigned t=(a&255)|LANE_BYTE;
    return t|(sign?t<<8:0);
}
void HELPER(egold_lane_flags)(uint32_t mask,uint32_t tag)
{
    unsigned t=lane_union(tag);
    for(unsigned i=0;i<5;i++) if(mask&(1u<<i)) lane_flags[i]=t;
}
void HELPER(egold_lane_cond)(uint32_t mask)
{
    unsigned sources=0;
    for(unsigned i=0;i<5;i++) if(mask&(1u<<i)) sources|=lane_flags[i];
    if(!mask) return;
    static uint32_t counts[256];
    uint32_t *n=&counts[sources&255];
    if(*n<UINT32_MAX) ++*n;
    if((*n&(*n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-lane-cond ns=%" PRId64 " classes=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),sources&255,*n);
}
'''
p.write_text(s)
p=root/"target/c166/translate.c"
s=p.read_text()
def replace(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
def after(a,b):
    replace(a,a+b)
def before(a,b):
    replace(a,b+a)
before("static TCGv_i32 load_bank(TCGv_ptr bank, uint32_t n, bool is_byte) {",r'''
/* The map exists only at translation time. A tag is its own runtime TCG
 * temporary. Only original actual load/store operands are inspected.
 * Per-instruction reset prevents temp-number reuse across guest insns. */
typedef struct { TCGv_i32 value, tag; } LaneTemp;
static __thread LaneTemp lane_temps[128];
static __thread unsigned lane_temp_count;
static bool lane_on(void) {
    return g_strcmp0(g_getenv("EGOLD_BYTE_TAINT"),"1")==0;
}
static TCGv_i32 lane_tag(TCGv_i32 v) {
    for(unsigned i=lane_temp_count;i>0;i--)
        if(lane_temps[i-1].value==v) return lane_temps[i-1].tag;
    return tcg_constant_i32(tcgv_i32_temp(v)->kind==TEMP_CONST?0:0x2020);
}
static void lane_bind(TCGv_i32 v, TCGv_i32 t) {
    if(lane_temp_count<ARRAY_SIZE(lane_temps))
        lane_temps[lane_temp_count++]=(LaneTemp){v,t};
}
static void lane_load_reg(TCGv_i32 v,TCGv_ptr bank,unsigned n,bool byte) {
    if(!lane_on()) return;
    TCGv_i32 t=tcg_temp_new_i32();
    gen_helper_egold_lane_reg_read(t,bank,tcg_constant_i32(n),tcg_constant_i32(byte));
    lane_bind(v,t);
}
static void lane_load_mem(TCGv_i32 v,TCGv_i32 addr,bool byte) {
    if(!lane_on()) return;
    TCGv_i32 t=tcg_temp_new_i32();
    gen_helper_egold_lane_mem_read(t,addr,tcg_constant_i32(byte?1:2));
    lane_bind(v,t);
}
static void lane_store_mem(TCGv_i32 v,TCGv_i32 addr,bool byte) {
    if(lane_on())
        gen_helper_egold_lane_mem_write(addr,tcg_constant_i32(byte?1:2),lane_tag(v));
}
static void lane_store_reg(TCGv_i32 v,TCGv_ptr bank,unsigned n,bool byte) {
    if(lane_on())
        gen_helper_egold_lane_reg_write(bank,tcg_constant_i32(n),
                                       tcg_constant_i32(byte),lane_tag(v));
}
static void lane_flag_tag(unsigned mask,TCGv_i32 value) {
    if(lane_on()) gen_helper_egold_lane_flags(tcg_constant_i32(mask),lane_tag(value));
}
static void lane_extend_tag(TCGv_i32 v,TCGv_i32 result,bool sign) {
    if(!lane_on()) return;
    TCGv_i32 t=tcg_temp_new_i32();
    gen_helper_egold_lane_extend(t,lane_tag(v),tcg_constant_i32(sign));
    lane_bind(result,t);
}
''')
after("        tcg_gen_ld8u_i32(value, bank, n);","\n        lane_load_reg(value, bank, n, true);")
replace("    if (HOST_BIG_ENDIAN)\n        tcg_gen_bswap16_i32(value, value, TCG_BSWAP_IZ | TCG_BSWAP_OZ);\n    return value;",
        "    if (HOST_BIG_ENDIAN)\n        tcg_gen_bswap16_i32(value, value, TCG_BSWAP_IZ | TCG_BSWAP_OZ);\n    lane_load_reg(value,bank,n,false);\n    return value;")
after("static void store_gpr(DisasContext *ctx, uint32_t n, TCGv_i32 value) {",
      "\n    lane_store_reg(value,ctx->write_bank,n,false);")
after("        tcg_gen_st8_i32(value, ctx->write_bank, n);",
      "\n        lane_store_reg(value,ctx->write_bank,n,true);")
after("    tcg_gen_qemu_ld_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));",
      "\n    lane_load_mem(value,addr,is_byte);")
after("    tcg_gen_qemu_st_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));",
      "\n    lane_store_mem(value,addr,is_byte);")
after("    gen_helper_load_word(value, tcg_env, addr);","\n    lane_load_mem(value,addr,false);")
after("    gen_helper_load_direct_word(value, tcg_env, addr, tcg_constant_i32(ctx->next_pc));",
      "\n    lane_load_mem(value,addr,false);")
after("        gen_helper_store_word(tcg_env, addr, value);","\n        lane_store_mem(value,addr,false);")
# Ordinary direct non-core SFR byte loads: keep the exact low lane.
replace("    tcg_gen_ext8u_i32(value, load_sfr(ctx, operand.addr));",
        "    TCGv_i32 source=load_sfr(ctx,operand.addr);\n    tcg_gen_ext8u_i32(value,source);\n    lane_extend_tag(source,value,false);")
after("    tcg_gen_mov_i32(cc_e, e);",
      "\n    if(lane_on()) gen_helper_egold_lane_flags(tcg_constant_i32(31),tcg_constant_i32(0x2020));")
after("    tcg_gen_mov_i32(cc_e, test_end_of_table(value, is_byte));",
      "\n    lane_flag_tag(1|2|16,value);")
after("    tcg_gen_movi_i32(cc_e, 1);",
      "\n    lane_flag_tag(1|2,value);\n    if(lane_on()) gen_helper_egold_lane_flags(tcg_constant_i32(16),tcg_constant_i32(0));")
# MOVBZ/MOVBS: precise low/high byte tags.
a="""    } else {
        tcg_gen_ext8u_i32(result, value);
    }
    return result;
}

static void set_extend_flags"""
replace(a,a.replace("    return result;","    lane_extend_tag(value,result,is_signed);\n    return result;",1))
# Use true ALU temporaries, not address-related GPR reads.
a="""static TCGv_i32 execute_alu(DisasContext *ctx, enum C166AluOp op, TCGv_i32 a, TCGv_i32 b, bool is_byte) {
    TCGv_i32 result = tcg_temp_new_i32();"""
after(a,r'''
    TCGv_i32 lane_result=NULL;
    if(lane_on()) {
        lane_result=tcg_temp_new_i32();
        gen_helper_egold_lane_alu(lane_result,lane_tag(a),lane_tag(b),
            tcg_constant_i32((is_byte?1:0)|((op==ALU_ADDC||op==ALU_SUBC)?2:0)));
    }''')
replace("            return add(ctx, a, b, op == ALU_ADDC, is_byte);",
        "            result=add(ctx,a,b,op==ALU_ADDC,is_byte);\n            goto lane_done;")
replace("            return subtract(ctx, a, b, op == ALU_SUBC, is_byte);",
        "            result=subtract(ctx,a,b,op==ALU_SUBC,is_byte);\n            goto lane_done;")
replace("    set_logic_flags(ctx, result, b, is_byte);\n    return result;",
        """    set_logic_flags(ctx, result, b, is_byte);
lane_done:
    if(lane_result) {
        lane_bind(result,lane_result);
        if(!ctx->is_psw_written && !ctx->are_flags_held) {
            /* Native logic clears C/V, and native E tests the source operand.
             * Preserve only the possible origin of the flag actually read. */
            if(op==ALU_AND||op==ALU_OR||op==ALU_XOR) {
                gen_helper_egold_lane_flags(tcg_constant_i32(1|2),lane_result);
                gen_helper_egold_lane_flags(tcg_constant_i32(4|8),tcg_constant_i32(0));
            }else{
                gen_helper_egold_lane_flags(tcg_constant_i32(1|2|4|8),lane_result);
            }
            gen_helper_egold_lane_flags(tcg_constant_i32(16),lane_tag(b));
        }
    }
    return result;""")
# Keep the architecture's condition-to-flag dependency; never record its truth.
after("static DisasCondition test_condition(enum C166Condition code) {",r'''
    if(lane_on()) {
        unsigned mask=0;
        switch(code) {
        case CC_NET: mask=2|16;break;
        case CC_Z: case CC_NZ: mask=2;break;
        case CC_V: case CC_NV: mask=4;break;
        case CC_N: case CC_NN: mask=1;break;
        case CC_C: case CC_NC: mask=8;break;
        case CC_SGT: case CC_SLE: mask=1|4|2;break;
        case CC_SLT: case CC_SGE: mask=1|4;break;
        case CC_UGT: case CC_ULE: mask=8|2;break;
        default: break;
        }
        if(mask) gen_helper_egold_lane_cond(tcg_constant_i32(mask));
    }''')
after("static void c166_tr_translate_insn(DisasContextBase *base, CPUState *_cs) {",
      "\n    lane_temp_count=0;")
# Direct PSW write invalidates prior flags instead of retaining stale origins.
after("static void store_sfr(DisasContext *ctx, uint32_t addr, TCGv_i32 value) {",
      "\n    if(lane_on() && addr==PSW_ADDR) gen_helper_egold_lane_flags(tcg_constant_i32(31),tcg_constant_i32(0x2020));")
p.write_text(s)
