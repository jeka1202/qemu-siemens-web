#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded aggregate conditional predecessor observation for fixed public literal.
Records executed predicate truth only; never changes guest state, emits raw PC,
operand/flag values, memory addresses or guest instructions. Shadow call history
and recent flag producer categories are diagnostic clues, not causal proof.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"target/c166/helper.h";s=p.read_text()
p.write_text(s+"\nDEF_HELPER_1(egold_literal_branch_code, void, i32)\nDEF_HELPER_1(egold_literal_branch, void, i32)\nDEF_HELPER_1(egold_literal_flags, void, i32)\nDEF_HELPER_3(egold_literal_alu_inputs, void, ptr, i32, i32)\nDEF_HELPER_2(egold_literal_ram_store, void, i32, i32)\nDEF_HELPER_3(egold_literal_ram_store_reg, void, ptr, i32, i32)\n")
p=root/"target/c166/op_helper.c";s=p.read_text()
a="void HELPER(egold_public_literal_read)(uint32_t address,uint32_t width,uint32_t data)"
assert s.count(a)==1
s=s.replace(a,r'''
typedef struct {
    unsigned op,left_kind,left_mem,right_kind,right_mem,left_ram_writer,left_ram_source,right_ram_writer,right_ram_source;
} LiteralAluInputs;
static LiteralAluInputs literal_inputs,literal_flag_inputs;
typedef struct {
    uint64_t seq,frame_seq,flag_seq;
    unsigned nesting,code,taken,flag_class,flag_mem,flag_mask;
    LiteralAluInputs inputs;
} LiteralBranch;
static LiteralBranch literal_branches[8192];
static uint64_t literal_branch_count,literal_flag_seq;
static unsigned literal_code,literal_memclass,literal_flag_class,literal_flag_mem,literal_flag_mask;
static unsigned ram_store_reg_seen,ram_store_reg_source;
static bool literal_branch_reported;
static uint64_t literal_branch_frame(void){
    for(int i=(int)literal_depth-1;i>=0;i--)
        if(literal_calls[i].nesting==literal_nesting)return literal_calls[i].seq;
    return 0;
}
void HELPER(egold_literal_branch_code)(uint32_t code){literal_code=code;}
static void literal_input_kind(void *bank,unsigned reg,unsigned *kind,unsigned *mem,unsigned *writer,unsigned *source){
    if(!bank||reg>=16||!literal_writers)return;
    LiteralWriter *w=g_hash_table_lookup(literal_writers,(uint8_t *)bank+2*reg);
    if(w&&w->origin.root_valid){*kind=w->origin.root_kind;*mem=w->origin.root_memory;
        *writer=w->origin.root_ram_writer;*source=w->origin.root_ram_source;}
}
void HELPER(egold_literal_alu_inputs)(void *bank,uint32_t reg,uint32_t byte){
    literal_inputs=(LiteralAluInputs){0};
    if(byte||!literal_alu_op)return;
    literal_inputs.op=literal_alu_op;
    if(reg>=16)literal_inputs.left_kind=12; /* direct SFR, not a tracked GPR */
    else literal_input_kind(bank,reg,&literal_inputs.left_kind,&literal_inputs.left_mem,
        &literal_inputs.left_ram_writer,&literal_inputs.left_ram_source);
    if(literal_alu_form==1)literal_inputs.right_kind=1;
    else if(literal_alu_form==2)literal_input_kind(literal_source_bank,literal_alu_reg,
        &literal_inputs.right_kind,&literal_inputs.right_mem,&literal_inputs.right_ram_writer,&literal_inputs.right_ram_source);
}
void HELPER(egold_literal_flags)(uint32_t mask){
    literal_flag_seq=literal_seq;literal_flag_class=literal_form_class;
    literal_flag_mem=literal_memclass;literal_flag_mask=mask;
    literal_flag_inputs=literal_inputs;
}
void HELPER(egold_literal_branch)(uint32_t taken){
    LiteralBranch *b=&literal_branches[literal_branch_count++%ARRAY_SIZE(literal_branches)];
    *b=(LiteralBranch){literal_seq,literal_branch_frame(),literal_flag_seq,
        literal_nesting,literal_code,taken,literal_flag_class,literal_flag_mem,literal_flag_mask,literal_flag_inputs};
}
/* Only source categories, never guest bytes, are kept here. Keys use the
 * resolved RAM backing object and byte offset internally, bounded per run. */
static GHashTable *literal_ram_regions;
static unsigned literal_ram_entries;
static void literal_ram_note(MemoryRegion *mr,hwaddr off,unsigned writer,unsigned source){
    if(!literal_ram_regions)literal_ram_regions=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,(GDestroyNotify)g_hash_table_unref);
    GHashTable *cells=g_hash_table_lookup(literal_ram_regions,mr);
    if(!cells){
        if(literal_ram_entries>=262144)return;
        cells=g_hash_table_new(g_direct_hash,g_direct_equal);g_hash_table_insert(literal_ram_regions,mr,cells);
    }
    gpointer key=GSIZE_TO_POINTER(off+1);
    if(!g_hash_table_contains(cells,key)){
        if(literal_ram_entries>=262144)return;
        literal_ram_entries++;
    }
    g_hash_table_insert(cells,key,GUINT_TO_POINTER(writer|(source<<8)));
}
static void literal_ram_note_read(MemoryRegion *mr,hwaddr off){
    if(!literal_ram_regions)return;
    GHashTable *cells=g_hash_table_lookup(literal_ram_regions,mr);
    unsigned meta=cells?GPOINTER_TO_UINT(g_hash_table_lookup(cells,GSIZE_TO_POINTER(off+1))):0;
    literal_ram_writer=literal_merge_memory(literal_ram_writer,meta&255);
    literal_ram_source=literal_merge_memory(literal_ram_source,meta>>8);
}
void HELPER(egold_literal_ram_store_reg)(void *bank,uint32_t reg,uint32_t byte){
    unsigned kind=0,mem=0,writer=0,source=0;
    ram_store_reg_seen=1;
    if(!byte)literal_input_kind(bank,reg,&kind,&mem,&writer,&source);
    ram_store_reg_source=source?source:mem;
}
void HELPER(egold_literal_ram_store)(uint32_t addr,uint32_t width){
    unsigned writer=3,source=0;
    if(ram_store_reg_seen){writer=1;source=ram_store_reg_source;}
    else if(literal_form_class==2){writer=2;source=literal_ram_source?literal_ram_source:literal_memclass;}
    RCU_READ_LOCK_GUARD();
    for(unsigned n=0;n<width;n++){
        hwaddr xlat=0,len=1;
        MemoryRegion *mr=address_space_translate(&address_space_memory,addr+n,&xlat,&len,true,MEMTXATTRS_UNSPECIFIED);
        if(mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr))literal_ram_note(mr,xlat,writer,source);
    }
}
static void literal_branch_memory(uint32_t addr,uint32_t width)
{
    RCU_READ_LOCK_GUARD();
    for(unsigned n=0;n<width;n++){
        hwaddr xlat=0,len=1;
        MemoryRegion *mr=address_space_translate(&address_space_memory,addr+n,
            &xlat,&len,false,MEMTXATTRS_UNSPECIFIED);
        unsigned kind=!mr?4:g_str_has_prefix(memory_region_name(mr),"cfi-flash[")?1:
            memory_region_is_ram(mr)?2:3;
        if(!literal_memclass)literal_memclass=kind;
        else if(literal_memclass!=kind)literal_memclass=4;
        literal_operand_memclass=literal_memclass;
        if(kind==2)literal_ram_note_read(mr,xlat);
    }
}
static void literal_branch_observe(void)
{
    if(literal_branch_reported)return;
    literal_branch_reported=true;
    unsigned rank=0;
    for(int i=(int)literal_depth-1;i>=0;i--){
        LiteralCall *f=&literal_calls[i];
        if(f->nesting!=literal_nesting)continue;
        rank++;
        uint64_t parent=0;
        if(i>0&&literal_calls[i-1].nesting==f->nesting)parent=literal_calls[i-1].seq;
        LiteralBranch *chosen=NULL;
        uint64_t available=MIN(literal_branch_count,ARRAY_SIZE(literal_branches));
        for(uint64_t n=0;n<available;n++){
            LiteralBranch *b=&literal_branches[(literal_branch_count-1-n)%ARRAY_SIZE(literal_branches)];
            if(b->seq>f->seq)continue;
            if(b->seq<parent)break;
            if(b->frame_seq==parent&&b->nesting==f->nesting){chosen=b;break;}
        }
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal-branch ns=%" PRId64 " rank=%u found=%u gap=%" PRIu64 " code=%u taken=%u flag_gap=%" PRIu64 " flag_class=%u flag_mem=%u mask=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),rank,(unsigned)(chosen!=NULL),
            chosen?f->seq-chosen->seq:0,chosen?chosen->code:0,chosen?chosen->taken:0,
            chosen&&chosen->flag_seq?chosen->seq-chosen->flag_seq:0,
            chosen?chosen->flag_class:0,chosen?chosen->flag_mem:0,chosen?chosen->flag_mask:0);
        if(chosen)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal-branch-operands ns=%" PRId64 " rank=%u op=%u left=%u leftmem=%u right=%u rightmem=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),rank,chosen->inputs.op,chosen->inputs.left_kind,
            chosen->inputs.left_mem,chosen->inputs.right_kind,chosen->inputs.right_mem);
        if(chosen)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal-branch-ram ns=%" PRId64 " rank=%u leftwriter=%u leftsource=%u rightwriter=%u rightsource=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),rank,chosen->inputs.left_ram_writer,chosen->inputs.left_ram_source,
            chosen->inputs.right_ram_writer,chosen->inputs.right_ram_source);
    }
}
'''+a,1)
# Step helper appears before these definitions: install state reset via a forward function.
a="void HELPER(egold_literal_step)(CPUC166State *env,uint32_t pc)"
assert s.count(a)==1
s=s.replace(a,"static void literal_branch_reset(void);\n"+a,1)
a="    literal_current_pc=pc;literal_seq++;"
assert s.count(a)==1
s=s.replace(a,a+"\n    literal_branch_reset();",1)
a="static bool literal_branch_reported;"
assert s.count(a)==1
s=s.replace(a,a+"\nstatic void literal_branch_reset(void){literal_code=literal_memclass=ram_store_reg_seen=ram_store_reg_source=0;literal_inputs=(LiteralAluInputs){0};}",1)
a="    if(!enabled||(width!=1&&width!=2)||address>=0x1000000)return;"
assert s.count(a)==1
s=s.replace(a,a+'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)literal_branch_memory(address,width);''',1)
a="    coverage|=bits;"
assert s.count(a)==1
s=s.replace(a,a+'''
    if(bits&&g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)literal_branch_observe();''',1)
p.write_text(s)
p=root/"target/c166/translate.c";s=p.read_text()
def insert(a,b):
    global s
    assert s.count(a)==1
    s=s.replace(a,a+b,1)
insert("    tcg_gen_mov_i32(cc_e, e);",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_flags(tcg_constant_i32(2));''')
insert("    tcg_gen_mov_i32(cc_e, test_end_of_table(value, is_byte));",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_flags(tcg_constant_i32(1));''')
insert("    tcg_gen_qemu_st_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store(addr,tcg_constant_i32(is_byte?1:2));''')
insert("        gen_helper_store_word(tcg_env, addr, value);",'''
        if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
            gen_helper_egold_literal_ram_store(addr,tcg_constant_i32(2));''')
for name in ("MOV_mr","MOV_indr","MOV_predec","MOV_dispr"):
    if name=="MOV_mr":
        bank="read_bank";reg="a->r>=SHORT_GPR_BASE?a->r-SHORT_GPR_BASE:16"
    else:
        bank="write_bank";reg="a->n"
    insert(f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{",f'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store_reg(ctx->{bank},tcg_constant_i32({reg}),tcg_constant_i32(a->byte));''')
insert("static bool trans_PUSH(DisasContext *ctx, arg_PUSH *a) {",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store_reg(ctx->read_bank,
            tcg_constant_i32(a->r>=SHORT_GPR_BASE?a->r-SHORT_GPR_BASE:16),tcg_constant_i32(0));''')
insert("static bool execute_alu_gpr(DisasContext *ctx, enum C166AluOp op, uint32_t n, TCGv_i32 a, TCGv_i32 b, bool is_byte) {",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_alu_inputs(ctx->write_bank,tcg_constant_i32(n),tcg_constant_i32(is_byte));''')
a="    TCGv_i32 a = load_short_sized(ctx, operand, is_byte);\n\n    if (op == ALU_CMP)"
assert s.count(a)==1
s=s.replace(a,'''    TCGv_i32 a = load_short_sized(ctx, operand, is_byte);
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_alu_inputs(ctx->read_bank,tcg_constant_i32(operand.is_gpr?operand.index:16),
            tcg_constant_i32(is_byte));

    if (op == ALU_CMP)''',1)
insert("static DisasCondition test_condition(enum C166Condition code) {",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_branch_code(tcg_constant_i32(code+1));''')
a="    if (condition.cond != TCG_COND_ALWAYS)\n        tcg_gen_brcondi_i32(tcg_invert_cond(condition.cond), condition.value, 0, skipped);"
assert s.count(a)==1
s=s.replace(a,'''
    if (condition.cond != TCG_COND_ALWAYS) {
        if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0){
            TCGv_i32 taken=tcg_temp_new_i32();
            tcg_gen_setcondi_i32(condition.cond,taken,condition.value,0);
            gen_helper_egold_literal_branch(taken);
        }
        tcg_gen_brcondi_i32(tcg_invert_cond(condition.cond), condition.value, 0, skipped);
    }''',1)
p.write_text(s)
