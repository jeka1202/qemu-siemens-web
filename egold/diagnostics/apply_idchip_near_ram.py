#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Track consumption of RAM bytes written near observed IDCHIP branches.
This is bounded temporal metadata, not proof of control dependence.
No guest bytes, addresses, PC or branch decisions are emitted.
"""
import argparse
from pathlib import Path
def apply(root):
    p=root/"target/c166/op_helper.c";s=p.read_text()
    def once(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a))
        s=s.replace(a,b,1)
    once('''static void literal_ram_note(MemoryRegion *mr,hwaddr off,unsigned writer,unsigned source){''','''static void idchip_near_ram_observe(unsigned group){
    static uint32_t counts[14];
    if(counts[group]<UINT32_MAX)++counts[group];
    uint32_t n=counts[group];
    if((n&(n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-idchip-near-ram ns=%" PRId64 " group=%u count=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,n);
}
static void literal_ram_note(MemoryRegion *mr,hwaddr off,unsigned writer,unsigned source,bool near_idchip,unsigned store_kind){''')
    once('''    g_hash_table_insert(cells,key,GUINT_TO_POINTER(writer|(source<<8)));
}''','''    unsigned prev=GPOINTER_TO_UINT(g_hash_table_lookup(cells,key));
    if((prev&(1u<<16))&&!(prev&(1u<<17)))idchip_near_ram_observe(3);
    if(near_idchip){idchip_near_ram_observe(0);idchip_near_ram_observe(store_kind==4?12:4+store_kind);}
    g_hash_table_insert(cells,key,GUINT_TO_POINTER(writer|(source<<8)|(near_idchip?((1u<<16)|(store_kind<<18)):0)));
}''')
    once('''    unsigned meta=cells?GPOINTER_TO_UINT(g_hash_table_lookup(cells,GSIZE_TO_POINTER(off+1))):0;
    literal_ram_writer=literal_merge_memory(literal_ram_writer,meta&255);
    literal_ram_source=literal_merge_memory(literal_ram_source,meta>>8);''','''    gpointer key=GSIZE_TO_POINTER(off+1);
    unsigned meta=cells?GPOINTER_TO_UINT(g_hash_table_lookup(cells,key)):0;
    literal_ram_writer=literal_merge_memory(literal_ram_writer,meta&255);
    literal_ram_source=literal_merge_memory(literal_ram_source,(meta>>8)&255);
    if(meta&(1u<<16)){
        bool consumed=(meta&(1u<<17))!=0;
        idchip_near_ram_observe(consumed?2:1);
        if(!consumed){
            unsigned store_kind=(meta>>18)&7;
            idchip_near_ram_observe(store_kind==4?13:8+store_kind);
            g_hash_table_insert(cells,key,GUINT_TO_POINTER(meta|(1u<<17)));
        }
    }''')
    once('''if(mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr))literal_ram_note(mr,xlat,writer,source);''','''if(mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr))literal_ram_note(mr,xlat,writer,source,follow,ram_store_reg_seen==3?4:ram_store_reg_seen==2?1:writer==1?0:writer==2?2:3);''')
    # Preserve prior origin behaviour; reserve helper argument 2 for explicit PUSH.
    once("    ram_store_reg_seen=1;\n    if(!byte)literal_input_kind", "    if(byte==3){if(ram_store_reg_seen!=2)ram_store_reg_seen=3;return;}\n    ram_store_reg_seen=byte==2?2:1;\n    if(byte!=1)literal_input_kind")
    once("if(ram_store_reg_seen){writer=1;source=ram_store_reg_source;}","if(ram_store_reg_seen==1||ram_store_reg_seen==2){writer=1;source=ram_store_reg_source;}")
    p.write_text(s)
    p=root/"target/c166/translate.c";s=p.read_text()
    once("""static bool trans_PUSH(DisasContext *ctx, arg_PUSH *a) {
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store_reg(ctx->read_bank,
            tcg_constant_i32(a->r>=SHORT_GPR_BASE?a->r-SHORT_GPR_BASE:16),tcg_constant_i32(0));""",
         """static bool trans_PUSH(DisasContext *ctx, arg_PUSH *a) {
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store_reg(ctx->read_bank,
            tcg_constant_i32(a->r>=SHORT_GPR_BASE?a->r-SHORT_GPR_BASE:16),tcg_constant_i32(2));""")
    once("static void push(DisasContext *ctx, TCGv_i32 value) {", """static void push(DisasContext *ctx, TCGv_i32 value) {
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_BRANCH"),"1")==0)
        gen_helper_egold_literal_ram_store_reg(tcg_env,tcg_constant_i32(16),tcg_constant_i32(3));""")
    p.write_text(s)
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("qemu",type=Path);a=ap.parse_args();apply(a.qemu)
