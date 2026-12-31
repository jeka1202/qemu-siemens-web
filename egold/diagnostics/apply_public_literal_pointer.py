#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Track last translated GPR write for actual fixed-literal reader.
Physical host backing pointer and PC stay internal; no register values or
addresses exported. Covers translator GPR stores, not all alias/PEC writes.
"""
from pathlib import Path
import re,sys
root=Path(sys.argv[1])
p=root/"target/c166/helper.h";s=p.read_text()
p.write_text(s+"\nDEF_HELPER_5(egold_literal_form, void, i32, ptr, i32, i32, i32)\nDEF_HELPER_2(egold_literal_gpr_write, void, ptr, i32)\nDEF_HELPER_2(egold_literal_pointer_step, void, ptr, i32)\nDEF_HELPER_3(egold_literal_alu_form, void, i32, i32, i32)\n")
p=root/"target/c166/op_helper.c";s=p.read_text()
a="static uint64_t literal_seq;"
assert s.count(a)==1
s=s.replace(a,a+r'''
typedef struct {
    uint32_t pc,kind,nesting;
    uint64_t seq;
    bool valid;
    uint32_t root_kind,root_nesting,copy_depth,root_memory,root_ram_writer,root_ram_source;
    uint32_t root_alu_op,root_alu_form,root_left_kind,root_right_kind;
    uint64_t root_seq,root_steps;
    bool root_valid;
} LiteralOrigin;
typedef struct {
    uint32_t pc,kind,nesting;
    uint64_t seq;
    LiteralOrigin origin,previous_origin;
    uint64_t increments,previous_increments;
} LiteralWriter;
static GHashTable *literal_writers;
static unsigned literal_form_kind,literal_form_ext,literal_form_class,literal_source_reg=16;
static uint8_t *literal_source_bank;
static unsigned literal_alu_op,literal_alu_form,literal_alu_reg=16,literal_operand_memclass;
static unsigned literal_ram_writer,literal_ram_source;
static uint32_t literal_writer_sites[64];
static unsigned literal_writer_count;
void HELPER(egold_literal_form)(uint32_t kind,void *bank,uint32_t reg,uint32_t mode,uint32_t opclass){
    literal_form_kind=kind;literal_form_ext=mode;literal_form_class=opclass;literal_source_bank=bank;literal_source_reg=reg;
}
void HELPER(egold_literal_alu_form)(uint32_t op,uint32_t form,uint32_t reg){
    literal_alu_op=op;literal_alu_form=form;literal_alu_reg=reg;
}
/* Source categories only. A nonzero origin means a tracked operand may
 * have come from that mapped class, not proof of bit-level dependency. */
static unsigned literal_merge_memory(unsigned a,unsigned b){
    if(!a)return b;
    if(!b||a==b)return a;
    return 4;
}
static void literal_writer_store(void *bank,uint32_t reg,uint32_t kind){
    if(!bank||reg>=16)return;
    gpointer key=(uint8_t *)bank+reg*2;
    if(!literal_writers)literal_writers=g_hash_table_new_full(g_direct_hash,g_direct_equal,NULL,g_free);
    LiteralWriter *w=g_hash_table_lookup(literal_writers,key);
    if(!w){
        if(g_hash_table_size(literal_writers)>=4096)return;
        w=g_new0(LiteralWriter,1);g_hash_table_insert(literal_writers,key,w);
    }
    LiteralOrigin previous=w->origin;
    uint64_t previous_increments=w->increments;
    LiteralOrigin lineage={.pc=literal_current_pc,.kind=kind,.nesting=literal_nesting,.seq=literal_seq,.valid=true,
        .root_kind=kind,.root_nesting=literal_nesting,.root_seq=literal_seq,.root_valid=kind!=0};
    if(kind>=3&&kind<=6){
        lineage.root_memory=literal_operand_memclass;
        if(literal_operand_memclass==2){lineage.root_ram_writer=literal_ram_writer;lineage.root_ram_source=literal_ram_source;}
    }
    if(kind==8&&literal_alu_form){
        lineage.root_alu_op=literal_alu_op;
        lineage.root_alu_form=literal_alu_form;
        lineage.root_left_kind=previous.root_valid?previous.root_kind:0;
        lineage.root_memory=previous.root_valid?previous.root_memory:0;
        lineage.root_ram_writer=previous.root_valid?previous.root_ram_writer:0;
        lineage.root_ram_source=previous.root_valid?previous.root_ram_source:0;
        if(literal_alu_form==1)lineage.root_right_kind=1;
        else if(literal_alu_form==2&&literal_source_bank&&literal_alu_reg<16){
            LiteralWriter *src=g_hash_table_lookup(literal_writers,literal_source_bank+literal_alu_reg*2);
            if(src&&src->origin.root_valid){
                lineage.root_right_kind=src->origin.root_kind;
                lineage.root_memory=literal_merge_memory(lineage.root_memory,src->origin.root_memory);
                lineage.root_ram_writer=literal_merge_memory(lineage.root_ram_writer,src->origin.root_ram_writer);
                lineage.root_ram_source=literal_merge_memory(lineage.root_ram_source,src->origin.root_ram_source);
            }
        }
    }
    if(kind==2){
        LiteralWriter *src=NULL;
        if(literal_source_bank&&literal_source_reg<16)
            src=g_hash_table_lookup(literal_writers,literal_source_bank+literal_source_reg*2);
        lineage.root_valid=src&&src->origin.root_valid;
        lineage.copy_depth=1;
        if(src&&src->origin.valid){
            lineage.root_kind=src->origin.root_kind;
            lineage.root_memory=src->origin.root_memory;
            lineage.root_ram_writer=src->origin.root_ram_writer;lineage.root_ram_source=src->origin.root_ram_source;
            lineage.root_nesting=src->origin.root_nesting;
            lineage.root_seq=src->origin.root_seq;
            lineage.copy_depth=src->origin.copy_depth+1;
            lineage.root_steps=src->origin.root_steps+src->increments;
            lineage.root_alu_op=src->origin.root_alu_op;
            lineage.root_alu_form=src->origin.root_alu_form;
            lineage.root_left_kind=src->origin.root_left_kind;
            lineage.root_right_kind=src->origin.root_right_kind;
        }
    }
    *w=(LiteralWriter){
        .pc=literal_current_pc,.kind=kind,.nesting=literal_nesting,.seq=literal_seq,
        .origin=lineage,
        .previous_origin=previous,.previous_increments=previous_increments
    };
}
void HELPER(egold_literal_gpr_write)(void *bank,uint32_t reg){
    literal_writer_store(bank,reg,literal_form_kind);
}
void HELPER(egold_literal_pointer_step)(void *bank,uint32_t reg){
    /* The immediately preceding generic GPR store already recorded
     * this executed update. Restore its prior semantic writer rather
     * than replacing the chain with the auto-increment itself. */
    if(!bank||reg>=16||!literal_writers)return;
    LiteralWriter *w=g_hash_table_lookup(literal_writers,(uint8_t *)bank+reg*2);
    if(!w||w->seq!=literal_seq)return;
    w->kind=11;
    w->origin=w->previous_origin;
    w->increments=w->previous_increments+1;
}
static void literal_pointer_observe(void){
    LiteralWriter *w=NULL;
    if(literal_writers&&literal_source_bank&&literal_source_reg<16)
        w=g_hash_table_lookup(literal_writers,literal_source_bank+literal_source_reg*2);
    if(w){
        bool seen=false;
        for(unsigned i=0;i<literal_writer_count;i++)seen|=literal_writer_sites[i]==w->pc;
        if(!seen&&literal_writer_count<ARRAY_SIZE(literal_writer_sites))
            literal_writer_sites[literal_writer_count++]=w->pc;
    }
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-pointer ns=%" PRId64 " form=%u ext=%u writer_seen=%u writer=%u gap=%" PRIu64 " writer_sites=%u same_nesting=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),literal_form_kind,literal_form_ext,(unsigned)(w!=NULL),
        w?w->kind:0,w?literal_seq-w->seq:0,literal_writer_count,(unsigned)(w&&w->nesting==literal_nesting));
    bool origin=w&&w->origin.valid;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-origin ns=%" PRId64 " seen=%u kind=%u gap=%" PRIu64 " increments=%" PRIu64 " same_nesting=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),(unsigned)origin,
        origin?w->origin.kind:0,origin?literal_seq-w->origin.seq:0,
        w?w->increments:0,(unsigned)(origin&&w->origin.nesting==literal_nesting));
    bool root=origin&&w->origin.root_valid;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-lineage ns=%" PRId64 " root=%u kind=%u gap=%" PRIu64 " copies=%u increments=%" PRIu64 " same_nesting=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),(unsigned)root,root?w->origin.root_kind:0,
        root?literal_seq-w->origin.root_seq:0,origin?w->origin.copy_depth:0,
        origin?w->origin.root_steps+w->increments:0,(unsigned)(root&&w->origin.root_nesting==literal_nesting));
    if(root&&w->origin.root_kind==8)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal-alu ns=%" PRId64 " op=%u form=%u left=%u right=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),w->origin.root_alu_op,w->origin.root_alu_form,
            w->origin.root_left_kind,w->origin.root_right_kind);
}
''',1)
a="    literal_current_pc=pc;literal_seq++;"
assert s.count(a)==1
s=s.replace(a,a+"\n    literal_form_kind=literal_form_ext=literal_form_class=0;literal_source_reg=16;literal_source_bank=NULL;literal_alu_op=literal_alu_form=literal_operand_memclass=literal_ram_writer=literal_ram_source=0;literal_alu_reg=16;",1)
a="    if(bits&&g_strcmp0(g_getenv(\"EGOLD_LITERAL_CONTEXT\"),\"1\")==0)literal_context_observe();"
assert s.count(a)==1
s=s.replace(a,a+'\n    if(bits&&g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)literal_pointer_observe();',1)
p.write_text(s)
p=root/"target/c166/translate.c";s=p.read_text()
def add(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,a+b,1)
add("    tcg_gen_st16_i32(value, ctx->write_bank, n * 2);",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)
        gen_helper_egold_literal_gpr_write(ctx->write_bank,tcg_constant_i32(n));''')
add("        tcg_gen_st8_i32(value, ctx->write_bank, n);",'''
        if(g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)
            gen_helper_egold_literal_gpr_write(ctx->write_bank,tcg_constant_i32(n/2));''')
add("    store_gpr(ctx, n, advanced);",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)
        gen_helper_egold_literal_pointer_step(ctx->write_bank,tcg_constant_i32(n));''')
# Distinguish source forms, and classify writers without copying operands.
forms={
 "MOV_ri":(1,"16"),"MOV_rd":(1,"16"),"MOV_rr":(2,"(a->byte ? 16 : a->m)"),"MOVBX_rr":(2,"16"),
 "MOV_rm":(3,"16"),"MOV_imem":(3,"16"),"MOVBX_rm":(3,"16"),
 "MOV_rind":(4,"a->m"),"MOV_rpost":(5,"a->m"),"MOV_rdisp":(6,"a->m"),
 "MOV_ii":(7,"a->m"),"MOV_posti":(7,"a->m"),"MOV_memi":(7,"a->n"),
 "ALU_rind":(4,"a->m"),"ALU_rpost":(5,"a->m"),"ALU_rm":(3,"16"),"CMPX_m":(3,"16")
}
def form(m):
    name=m.group(1)
    if name in forms:k,n=forms[name]
    elif name.startswith(("ALU_","CMPX_")):k,n=8,"16"
    elif name in ("BSET","BCLR","BFLDL","BFLDH","BCMP","BMOV","BMOVN","BAND","BOR","BXOR"):k,n=9,"16"
    elif name.startswith(("SHL_","SHR_","ASHR_","ROL_","ROR_")):k,n=10,"16"
    else:return m.group(0)
    opclass=2 if name in ("MOV_ii","MOV_posti","MOV_ipost","MOV_memi","MOV_imem") else 1 if name.startswith("MOV") else 3 if name.startswith(("ALU_","CMPX_")) else 4
    alu=""
    if name in ("ALU_rr","ALU_rd","ALU_ri"):
        src="a->m" if name=="ALU_rr" else "16"
        form_kind=2 if name=="ALU_rr" else 1
        alu=f'''
    if(!a->byte&&g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)
        gen_helper_egold_literal_alu_form(tcg_constant_i32(a->op==ALU_ADD?1:a->op==ALU_ADDC?2:
            a->op==ALU_SUB?3:a->op==ALU_SUBC?4:a->op==ALU_XOR?5:a->op==ALU_AND?6:
            a->op==ALU_OR?7:8),tcg_constant_i32({form_kind}),tcg_constant_i32({src}));'''
    return m.group(0)+f'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_POINTER"),"1")==0)
        gen_helper_egold_literal_form(tcg_constant_i32({k}),ctx->read_bank,
            tcg_constant_i32({n}),tcg_constant_i32(ext_mode(ctx)),tcg_constant_i32({opclass}));'''+alu
s=re.sub(r"static bool trans_([A-Z][A-Za-z0-9_]*)\(DisasContext \*ctx, arg_[A-Za-z0-9_]+ \*[A-Za-z_][A-Za-z0-9_]*\) \{",form,s)
p.write_text(s)
