#!/usr/bin/env python3
"""Extend existing bounded error-branch categories with RAM writer source forms.
No guest bytes, PCs, raw registers, offsets or instructions emitted.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"target/c166/op_helper.c"
s=p.read_text()
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("root_memory,root_ram_writer,root_ram_source;", "root_memory,root_ram_writer,root_ram_source,root_ram_kind,root_ram_store_type;")
once("static unsigned literal_ram_writer,literal_ram_source;",'''static unsigned literal_ram_writer,literal_ram_source,literal_ram_kind,literal_ram_store_type;
static unsigned literal_merge_origin(unsigned a,unsigned b){
    return !a?b:!b||a==b?a:15;
}''')
once("literal_ram_writer=literal_ram_source=0;literal_alu_reg=16;",
     "literal_ram_writer=literal_ram_source=literal_ram_kind=literal_ram_store_type=0;literal_alu_reg=16;")
once("lineage.root_ram_source=literal_ram_source;}", "lineage.root_ram_source=literal_ram_source;lineage.root_ram_kind=literal_ram_kind;lineage.root_ram_store_type=literal_ram_store_type;}")
once("lineage.root_ram_source=previous.root_valid?previous.root_ram_source:0;",
     """lineage.root_ram_source=previous.root_valid?previous.root_ram_source:0;
        lineage.root_ram_kind=previous.root_valid?previous.root_ram_kind:0;
        lineage.root_ram_store_type=previous.root_valid?previous.root_ram_store_type:0;""")
once("lineage.root_ram_source=literal_merge_memory(lineage.root_ram_source,src->origin.root_ram_source);",
     """lineage.root_ram_source=literal_merge_memory(lineage.root_ram_source,src->origin.root_ram_source);
                lineage.root_ram_kind=literal_merge_origin(lineage.root_ram_kind,src->origin.root_ram_kind);
                lineage.root_ram_store_type=literal_merge_origin(lineage.root_ram_store_type,src->origin.root_ram_store_type);""")
once("lineage.root_ram_writer=src->origin.root_ram_writer;lineage.root_ram_source=src->origin.root_ram_source;",
     "lineage.root_ram_writer=src->origin.root_ram_writer;lineage.root_ram_source=src->origin.root_ram_source;lineage.root_ram_kind=src->origin.root_ram_kind;lineage.root_ram_store_type=src->origin.root_ram_store_type;")
once("    unsigned left_idchip_alu,right_idchip_alu;", """    unsigned left_idchip_alu,right_idchip_alu;
    unsigned left_ram_kind,right_ram_kind,left_ram_store_type,right_ram_store_type;""")
once("static unsigned ram_store_reg_seen,ram_store_reg_source;", "static unsigned ram_store_reg_seen,ram_store_reg_source,ram_store_reg_kind;")
once("literal_memclass=ram_store_reg_seen=ram_store_reg_source=0;", "literal_memclass=ram_store_reg_seen=ram_store_reg_source=ram_store_reg_kind=0;")
once("static unsigned literal_idchip_previous_alu(void *bank,unsigned reg){",'''static void literal_ram_forms(void *bank,unsigned reg,unsigned *kind,unsigned *store_type){
    if(!bank||reg>=16||!literal_writers)return;
    LiteralWriter *w=g_hash_table_lookup(literal_writers,(uint8_t *)bank+2*reg);
    if(w&&w->origin.root_valid){*kind=w->origin.root_ram_kind;*store_type=w->origin.root_ram_store_type;}
}
static unsigned literal_idchip_previous_alu(void *bank,unsigned reg){''')
once("    if(reg<16)literal_inputs.left_idchip_alu=literal_idchip_previous_alu(bank,reg);",'''    if(reg<16)literal_ram_forms(bank,reg,&literal_inputs.left_ram_kind,&literal_inputs.left_ram_store_type);
    if(literal_alu_form==2)literal_ram_forms(literal_source_bank,literal_alu_reg,&literal_inputs.right_ram_kind,&literal_inputs.right_ram_store_type);
    if(reg<16)literal_inputs.left_idchip_alu=literal_idchip_previous_alu(bank,reg);''')
once("unsigned source,bool near_idchip,unsigned store_kind){", "unsigned source,bool near_idchip,unsigned store_kind,unsigned src_kind){")
once("writer|(source<<8)|(near_idchip?((1u<<16)|(store_kind<<18)):0)", "writer|(source<<8)|(near_idchip?((1u<<16)|(store_kind<<18)):0)|((src_kind&15)<<24)|((store_kind+1)<<28)")
once("    literal_ram_source=literal_merge_memory(literal_ram_source,(meta>>8)&255);",'''    literal_ram_source=literal_merge_memory(literal_ram_source,(meta>>8)&255);
    literal_ram_kind=literal_merge_origin(literal_ram_kind,(meta>>24)&15);
    literal_ram_store_type=literal_merge_origin(literal_ram_store_type,(meta>>28)&7);''')
once("    ram_store_reg_source=source?source:mem;", "    ram_store_reg_source=source?source:mem;ram_store_reg_kind=byte==1?0:reg>=16?12:kind;")
once("literal_ram_note(mr,xlat,writer,source,follow,ram_store_reg_seen==3?4:ram_store_reg_seen==2?1:writer==1?0:writer==2?2:3);",
     "literal_ram_note(mr,xlat,writer,source,follow,ram_store_reg_seen==3?4:ram_store_reg_seen==2?1:writer==1?0:writer==2?2:3,writer==1?ram_store_reg_kind:writer==2?7:0);")
once("            chosen->inputs.right_ram_writer,chosen->inputs.right_ram_source);",r'''            chosen->inputs.right_ram_writer,chosen->inputs.right_ram_source);
        if(chosen)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-public-literal-ram-forms ns=%" PRId64 " rank=%u left=%u lefttype=%u right=%u righttype=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),rank,chosen->inputs.left_ram_kind,chosen->inputs.left_ram_store_type,
            chosen->inputs.right_ram_kind,chosen->inputs.right_ram_store_type);''')
p.write_text(s)
