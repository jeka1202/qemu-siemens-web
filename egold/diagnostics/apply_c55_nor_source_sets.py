#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in bounded ordinary-NOR source sets for live comparison provenance.

The existing 16 low bits keep byte source classes. In this mode the upper
16 bits are an immutable interned union of at most eight observed ordinary
NOR byte offsets. A word's set is conservatively copied to both byte lanes,
so the sets are possible observed origins, not a mathematically exact slice.
Capacity/unsupported-path loss propagates as unknown. No guest addresses,
values, offsets, identities or tokens are published. Only the temporary
keyed comparison file gains a token, set size and observed-code-page count.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
def after(path,a,b):edit(path,a,a+b)
p="hw/block/cfi-flash/cfi-flash.c"
f=root/p
f.write_text(f.read_text()+r'''
/* Ordinary array offsets only. Keep the offset in the process. */
bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result)
{
    Object *owner=memory_region_owner(mr);
    if(!owner || !object_dynamic_cast(owner,TYPE_CFI_FLASH))return false;
    CFIFlashState *flash=CFI_FLASH(owner);
    for(uint32_t i=0;i<flash->parts_n;i++){
        CFIFlashPart *part=flash->parts[i];
        if(&part->mem!=mr)continue;
        if(!part->read_array || part_offset>=part->size)return false;
        uint64_t off=(uint64_t)flash->offset+part->offset+part_offset;
        if(off>=0x800000)return false;
        *result=(uint32_t)off;return true;
    }
    return false;
}
''')
p="target/c166/op_helper.c"
after(p,'#include "qemu/osdep.h"',r'''
static void lane_exact_note_pc(uint32_t pc);
''')
after(p,"    literal_current_pc=pc;literal_seq++;","\n    lane_exact_note_pc(pc);")
# The representation is separate from the old byte-mask mode.
edit(p,"static bool lane_const_origin_enabled(void)",r'''
#define LANE_SRC_UNKNOWN 65535u
#define LANE_SRC_MAX 8u
typedef struct { unsigned n; uint32_t bytes[LANE_SRC_MAX]; } LaneSrcSet;
static LaneSrcSet lane_src_sets[LANE_SRC_UNKNOWN];
static unsigned lane_src_count;
static GHashTable *lane_src_intern;
static bool lane_src_codepages[0x800000/4096];
static uint32_t lane_src_last_pcpage=UINT32_MAX;
bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result);
static bool lane_exact_mode(void)
{
    static int mode=-1;
    if(mode<0)mode=g_strcmp0(g_getenv("EGOLD_LANE_EXACT_ORIGINS"),"1")==0;
    return mode;
}
static guint lane_src_hash(gconstpointer ptr)
{
    const LaneSrcSet *s=ptr;guint h=s->n;
    for(unsigned i=0;i<s->n;i++)h=(h*16777619u)^s->bytes[i];
    return h;
}
static gboolean lane_src_equal(gconstpointer ap,gconstpointer bp)
{
    const LaneSrcSet *a=ap,*b=bp;
    return a->n==b->n && !memcmp(a->bytes,b->bytes,a->n*sizeof(uint32_t));
}
static unsigned lane_src_intern_set(const LaneSrcSet *s)
{
    if(!s->n)return 0;
    if(!lane_src_intern)lane_src_intern=g_hash_table_new(lane_src_hash,lane_src_equal);
    gpointer existing=g_hash_table_lookup(lane_src_intern,s);
    if(existing)return GPOINTER_TO_UINT(existing);
    if(lane_src_count>=LANE_SRC_UNKNOWN-1)return LANE_SRC_UNKNOWN;
    unsigned id=++lane_src_count;
    lane_src_sets[id]=*s;
    g_hash_table_insert(lane_src_intern,&lane_src_sets[id],GUINT_TO_POINTER(id));
    return id;
}
static unsigned lane_src_join(unsigned a,unsigned b)
{
    if(a==LANE_SRC_UNKNOWN || b==LANE_SRC_UNKNOWN)return LANE_SRC_UNKNOWN;
    if(!a || a==b)return b;
    if(!b)return a;
    if(a>lane_src_count || b>lane_src_count)return LANE_SRC_UNKNOWN;
    const LaneSrcSet *x=&lane_src_sets[a],*y=&lane_src_sets[b];
    LaneSrcSet s={0};unsigned i=0,j=0;
    while(i<x->n || j<y->n){
        uint32_t next;
        if(j==y->n || (i<x->n && x->bytes[i]<y->bytes[j]))next=x->bytes[i++];
        else if(i==x->n || y->bytes[j]<x->bytes[i])next=y->bytes[j++];
        else{next=x->bytes[i++];j++;}
        if(s.n==LANE_SRC_MAX)return LANE_SRC_UNKNOWN;
        s.bytes[s.n++]=next;
    }
    return lane_src_intern_set(&s);
}
static unsigned lane_src_from_array(const MemoryRegion *mr,hwaddr off)
{
    uint32_t byte;
    if(!egold_cfi_observed_file_offset(mr,off,&byte))return LANE_SRC_UNKNOWN;
    LaneSrcSet s={.n=1,.bytes={byte}};
    return lane_src_intern_set(&s);
}
static void lane_exact_note_pc(uint32_t pc)
{
    if(!lane_exact_mode())return;
    /* Record only pages containing an observed executed instruction start.
     * Cache only successive page visits, not assumed permanent mapping. */
    uint32_t page=pc>>12;
    if(page==lane_src_last_pcpage)return;
    lane_src_last_pcpage=page;
    RCU_READ_LOCK_GUARD();
    hwaddr off=0,len=1;
    MemoryRegion *mr=address_space_translate(&address_space_memory,pc&C166_ADDR_MASK,
        &off,&len,false,MEMTXATTRS_UNSPECIFIED);
    uint32_t byte;
    if(mr&&egold_cfi_observed_file_offset(mr,off,&byte))
        lane_src_codepages[byte>>12]=true;
}
static bool lane_const_origin_enabled(void)''')
after(p,"static bool lane_const_origin_enabled(void)\n{","\n    if(lane_exact_mode())return false;")
edit(p,"    return ((packed>>16)|(packed>>24))&255;",
     "    return lane_exact_mode()?packed>>16:((packed>>16)|(packed>>24))&255;")
after(p,"    return lane_exact_mode()?packed>>16:((packed>>16)|(packed>>24))&255;\n}",r'''
static unsigned lane_origin_merge(unsigned a,unsigned b)
{
    return lane_exact_mode()?lane_src_join(a,b):(a|b);
}
static unsigned lane_origin_pair(unsigned a,unsigned b)
{
    return lane_origin_merge(lane_origin_union(a),lane_origin_union(b));
}
static uint32_t lane_high_tag(uint32_t tag)
{
    return lane_exact_mode()?((tag>>8)&255)|(tag&0xffff0000u):tag>>8;
}
uint32_t egold_lane_native_high_tag(uint32_t tag)
{
    return lane_high_tag(tag);
}
''')
# Word sets conservatively follow both lanes; an unobserved RAM path is unknown.
edit(p,"uint8_t tags[LANE_PAGE_BYTES],origin[LANE_PAGE_BYTES],valid[LANE_PAGE_BYTES/8];",
     "uint8_t tags[LANE_PAGE_BYTES],valid[LANE_PAGE_BYTES/8]; uint16_t origin[LANE_PAGE_BYTES];")
edit(p,"    if (!p || !lane_cells) return LANE_RAM;",
     "    if (!p || !lane_cells) return LANE_RAM|(lane_exact_mode()?(LANE_SRC_UNKNOWN<<16):0);")
edit(p,"    return LANE_RAM|(lane_cells_dropped?LANE_UNKNOWN:0);",
     "    return LANE_RAM|(lane_cells_dropped?LANE_UNKNOWN:0)|(lane_exact_mode()?(LANE_SRC_UNKNOWN<<16):0);")
edit(p,"    page->origin[offset]=(tag>>16)&255;",
     "    page->origin[offset]=lane_exact_mode()?tag>>16:(tag>>16)&255;")
edit(p,"    return byte ? lane_get(p)|LANE_BYTE : lane_get(p)|(lane_get(p+1)<<8);",
r'''    if(!lane_exact_mode())return byte ? lane_get(p)|LANE_BYTE : lane_get(p)|(lane_get(p+1)<<8);
    uint32_t lo=lane_get(p);
    if(byte)return lo|LANE_BYTE;
    uint32_t hi=lane_get(p+1);
    return (lo&255)|((hi&255)<<8)|(lane_origin_pair(lo,hi)<<16);''')
edit(p,"    if (!byte) lane_put(p+1,tag>>8);",
     "    if (!byte) lane_put(p+1,lane_high_tag(tag));")
edit(p,"                if(!lane_writer_origin_enabled())tag|=(mode==1?lane_public_nor_relation(mr,off):LM_UNCLASSIFIED)<<16;",
     "                if(lane_exact_mode())tag|=(mode==1?lane_src_from_array(mr,off):LANE_SRC_UNKNOWN)<<16;\n                else if(!lane_writer_origin_enabled())tag|=(mode==1?lane_public_nor_relation(mr,off):LM_UNCLASSIFIED)<<16;")
edit(p,"        packed|=(tag&0x00ff00ffu)<<(8*n);",
r'''        if(lane_exact_mode()){
            if(!mr)tag|=LANE_SRC_UNKNOWN<<16;
            unsigned origin=lane_origin_pair(packed,tag);
            packed=(packed&0xffffu)|((tag&255)<<(8*n))|(origin<<16);
        }else packed|=(tag&0x00ff00ffu)<<(8*n);''')
edit(p,"            unsigned t=(tag>>(8*n))|(width==1?LANE_BYTE:0);",
     "            unsigned t=(n?lane_high_tag(tag):tag)|(width==1?LANE_BYTE:0);")
edit(p,"            if((t&LANE_NOR)||(lane_const_origin_enabled()&&(t&0x00800000u)))t|=LM_RAM_TRANSIT<<16;",
     "            if(!lane_exact_mode()&&((t&LANE_NOR)||(lane_const_origin_enabled()&&(t&0x00800000u))))t|=LM_RAM_TRANSIT<<16;")
edit(p,"    unsigned meta=lane_origin_union(a|b);",
     "    unsigned meta=lane_origin_pair(a,b);")
edit(p,"        meta|=lane_flag_origin[3]|lane_flag_origin[1];",
     "        meta=lane_origin_merge(meta,lane_origin_merge(lane_flag_origin[3],lane_flag_origin[1]));")
edit(p,"    if((tag&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;",
     "    if(lane_exact_mode())return ((mode&1)?tag:tag*257u)|(meta<<16);\n    if((tag&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;")
edit(p,"    unsigned t=(a&0x00ff00ffu)|LANE_BYTE;",
     "    if(lane_exact_mode()){unsigned t=(a&255)|LANE_BYTE;return t|(sign?t<<8:0)|(a&0xffff0000u);}\n    unsigned t=(a&0x00ff00ffu)|LANE_BYTE;")
edit(p,"    unsigned meta=lane_origin_union(tag);if((lane_union(tag)&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;",
     "    unsigned meta=lane_origin_union(tag);if(lane_exact_mode())return lane_union(tag)*257u|(meta<<16);\n    if((lane_union(tag)&LANE_NOR)||(lane_const_origin_enabled()&&(meta&128)))meta|=LM_ALU_TRANSIT;")
edit(p,"    return bit<16?(x>>(8*(bit/8)))&0x00ff00ffu:LANE_UNKNOWN;",
     "    if(lane_exact_mode())return bit<16?((x>>(8*(bit/8)))&255)|(x&0xffff0000u):LANE_UNKNOWN|(LANE_SRC_UNKNOWN<<16);\n    return bit<16?(x>>(8*(bit/8)))&0x00ff00ffu:LANE_UNKNOWN;")
edit(p,"    return bit<16?x|((y&0x00ff00ffu)<<(8*(bit/8))):LANE_UNKNOWN*257;",
     "    if(lane_exact_mode())return bit<16?((x&0xffffu)|((y&255)<<(8*(bit/8)))|(lane_origin_pair(x,y)<<16)):LANE_UNKNOWN*257u|(LANE_SRC_UNKNOWN<<16);\n    return bit<16?x|((y&0x00ff00ffu)<<(8*(bit/8))):LANE_UNKNOWN*257;")
edit(p,"    return lane_union(a|b)|(lane_origin_union(a|b)<<16);",
     "    return lane_union(a|b)|(lane_origin_pair(a,b)<<16);")
edit(p,"            lm|=lane_left_origin[i];rm|=lane_right_origin[i];",
     "            lm=lane_origin_merge(lm,lane_left_origin[i]);rm=lane_origin_merge(rm,lane_right_origin[i]);")
# Native PSW state is tracked separately; direct loads of saved PSW also need the
# conservative union of its origins, with unknown for the untracked high byte.
edit(p,"    egold_lane_native_write_tag(addr,2,joined|(LANE_UNKNOWN<<8));",
r'''    unsigned origin=0;
    if(lane_exact_mode())for(unsigned i=0;i<5;i++)origin=lane_origin_merge(origin,lane_flag_origin[i]);
    egold_lane_native_write_tag(addr,2,joined|(LANE_UNKNOWN<<8)|(origin<<16));''')
# Keep odd-footprint paths conservative, including high byte stores.
edit(p,"        HELPER(egold_lane_mem_write)(addr,1,tag>>8);",
     "        HELPER(egold_lane_mem_write)(addr,1,lane_high_tag(tag));")
edit(p,"        result=HELPER(egold_lane_mem_read)(addr,1)&0x00ff00ffu;",
     "        result=HELPER(egold_lane_mem_read)(addr,1)&(lane_exact_mode()?0xffff00ffu:0x00ff00ffu);")
edit(p,"        uint32_t high=HELPER(egold_lane_mem_read)(addr,1)&0x00ff00ffu;\n        result=(high<<8)|(xbus?0:LANE_UNKNOWN);",
r'''        uint32_t high=HELPER(egold_lane_mem_read)(addr,1);
        if(lane_exact_mode())result=((high&255)<<8)|(xbus?(high&0xffff0000u):(LANE_UNKNOWN|(LANE_SRC_UNKNOWN<<16)));
        else result=((high&0x00ff00ffu)<<8)|(xbus?0:LANE_UNKNOWN);''')
after(p,"    if(lane_cells)g_hash_table_remove_all(lane_cells);",
      "\n    lane_src_last_pcpage=UINT32_MAX;memset(lane_src_codepages,0,sizeof(lane_src_codepages));")
# Older category output must not publish opaque handle numbers as masks.
edit(p,"                r->left_origin&255,r->right_origin&255);",
     "                lane_exact_mode()?0:r->left_origin&255,lane_exact_mode()?0:r->right_origin&255);")
# Include the ordinary-source set only in the same discarded keyed file.
edit(p,"    fprintf(f,\"%u %u %u %s %s %s %s %s\\n\",lane_control_reports,rank,r->kind-1,pc,a,b,z,branch);",
r'''    fprintf(f,"%u %u %u %s %s %s %s %s",lane_control_reports,rank,r->kind-1,pc,a,b,z,branch);
    if(lane_exact_mode()){
        unsigned id=r->left_origin;
        if(!id||id==LANE_SRC_UNKNOWN||id>lane_src_count||(r->left&LANE_UNKNOWN))
            fprintf(f," 0 0 -");
        else{
            const LaneSrcSet *src=&lane_src_sets[id];
            unsigned page_count=0;
            guint8 msg[2+4*LANE_SRC_MAX]={6,src->n};
            for(unsigned i=0;i<src->n;i++){
                uint32_t n=src->bytes[i];
                page_count+=lane_src_codepages[n>>12];
                for(unsigned j=0;j<4;j++)msg[2+4*i+j]=(n>>(8*j))&255;
            }
            const gchar *key=g_getenv("EGOLD_CMP_EQUALITY_KEY");
            gchar *token=g_compute_hmac_for_data(G_CHECKSUM_SHA256,(const guchar*)key,strlen(key),msg,2+4*src->n);
            fprintf(f," %u %u %s",src->n,page_count,token);
            g_free(token);
        }
    }
    fputc('\n',f);''')
after("target/c166/cpu.h","uint32_t egold_lane_native_increment_tag(uint32_t tag);","\nuint32_t egold_lane_native_high_tag(uint32_t tag);")
edit("hw/ifx16/pec/transfer.c",
     "                egold_lane_native_pec_write_tag(target_addr,1,tag>>8);\n                egold_lane_native_pec_check(target_addr,1,tag>>8);",
     "                uint32_t high=egold_lane_native_high_tag(tag);\n                egold_lane_native_pec_write_tag(target_addr,1,high);\n                egold_lane_native_pec_check(target_addr,1,high);")

# Exact-origin mode must not turn constant metadata into intern handles.
edit("target/c166/translate.c", '    bool mode=g_strcmp0(g_getenv("EGOLD_LANE_CONSTANT_ORIGINS"),"1")==0 &&', '    bool mode=g_strcmp0(g_getenv("EGOLD_LANE_EXACT_ORIGINS"),"1")!=0 &&\n        g_strcmp0(g_getenv("EGOLD_LANE_CONSTANT_ORIGINS"),"1")==0 &&')
