#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only fidelity of observed ordinary-array source backing to CMP.
Retain bytes internally only while sampling, never emit them or offsets.
Only a singleton byte or a contiguous two-byte word can yield a verdict.
Other, mixed, unsupported or overapproximated sources stay unknown.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p="hw/block/cfi-flash/cfi-flash.c"
edit(p,"bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result)",
       "bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result,uint8_t *sample)")
edit(p,"        *result=(uint32_t)off;return true;",
       "        *result=(uint32_t)off;if(sample)*sample=part->storage[part_offset];return true;")
p="target/c166/op_helper.c"
edit(p,"typedef struct { unsigned n; uint32_t bytes[LANE_SRC_MAX]; } LaneSrcSet;",
       "typedef struct { unsigned n; uint32_t bytes[LANE_SRC_MAX]; uint8_t samples[LANE_SRC_MAX]; } LaneSrcSet;")
edit(p,"bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result);",
       "bool egold_cfi_observed_file_offset(const MemoryRegion *mr,hwaddr part_offset,uint32_t *result,uint8_t *sample);")
edit(p,"static guint lane_src_hash(gconstpointer ptr)",r'''static bool lane_fidelity_mode(void)
{
    static int mode=-1;
    if(mode<0)mode=g_strcmp0(g_getenv("EGOLD_LANE_VALUE_FIDELITY"),"1")==0;
    return mode && lane_exact_mode();
}
/* 0 unknown, 1 matches ordinary backing in architectural little endian,
 * 2 differs. This is a fidelity observation, never an error predicate. */
static unsigned lane_fidelity(const LaneSrcSet *s,bool byte,uint32_t operand)
{
    if(byte && s->n==1)return s->samples[0]==(operand&255)?1:2;
    if(!byte && s->n==2 && s->bytes[1]==s->bytes[0]+1){
        unsigned word=s->samples[0]|((unsigned)s->samples[1]<<8);
        return word==(operand&65535)?1:2;
    }
    return 0;
}
static void lane_fidelity_fixture(void)
{
    if(g_strcmp0(g_getenv("EGOLD_LANE_VALUE_FIDELITY_TEST"),"1")!=0)return;
    LaneSrcSet dummy={.n=2,.bytes={8,9},.samples={0x34,0x12}};
    g_assert(lane_fidelity(&dummy,false,0x1234)==1);
    g_assert(lane_fidelity(&dummy,false,0x3412)==2);
    g_assert(lane_fidelity(&dummy,true,0x34)==0);
    dummy.bytes[1]=10;
    g_assert(lane_fidelity(&dummy,false,0x1234)==0);
    dummy.n=1;
    g_assert(lane_fidelity(&dummy,true,0x34)==1);
}
static guint lane_src_hash(gconstpointer ptr)''')
edit(p,"    for(unsigned i=0;i<s->n;i++)h=(h*16777619u)^s->bytes[i];",
       "    for(unsigned i=0;i<s->n;i++)h=(h*16777619u)^s->bytes[i]^(lane_fidelity_mode()?s->samples[i]:0);")
edit(p,"    return a->n==b->n && !memcmp(a->bytes,b->bytes,a->n*sizeof(uint32_t));",
       "    return a->n==b->n && !memcmp(a->bytes,b->bytes,a->n*sizeof(uint32_t)) && (!lane_fidelity_mode()||!memcmp(a->samples,b->samples,a->n));")
edit(p,"""        uint32_t next;
        if(j==y->n || (i<x->n && x->bytes[i]<y->bytes[j]))next=x->bytes[i++];
        else if(i==x->n || y->bytes[j]<x->bytes[i])next=y->bytes[j++];
        else{next=x->bytes[i++];j++;}
        if(s.n==LANE_SRC_MAX)return LANE_SRC_UNKNOWN;
        s.bytes[s.n++]=next;""",r'''        uint32_t next;uint8_t sample=0;
        if(j==y->n || (i<x->n && x->bytes[i]<y->bytes[j])){next=x->bytes[i];sample=x->samples[i++];}
        else if(i==x->n || y->bytes[j]<x->bytes[i]){next=y->bytes[j];sample=y->samples[j++];}
        else{
            if(lane_fidelity_mode() && x->samples[i]!=y->samples[j])return LANE_SRC_UNKNOWN;
            next=x->bytes[i];sample=x->samples[i++];j++;
        }
        if(s.n==LANE_SRC_MAX)return LANE_SRC_UNKNOWN;
        s.bytes[s.n]=next;s.samples[s.n++]=sample;''')
edit(p,"""    uint32_t byte;
    if(!egold_cfi_observed_file_offset(mr,off,&byte))return LANE_SRC_UNKNOWN;
    LaneSrcSet s={.n=1,.bytes={byte}};""",r'''    uint32_t byte;uint8_t sample=0;
    if(!egold_cfi_observed_file_offset(mr,off,&byte,lane_fidelity_mode()?&sample:NULL))return LANE_SRC_UNKNOWN;
    LaneSrcSet s={.n=1,.bytes={byte},.samples={sample}};''')
edit(p,"    if(mr&&egold_cfi_observed_file_offset(mr,off,&byte))",
       "    if(mr&&egold_cfi_observed_file_offset(mr,off,&byte,NULL))")
edit(p,"    if(lane_exact_mode()){\n        unsigned id=r->left_origin;",
       "    if(lane_exact_mode()){\n        unsigned fidelity=0;\n        if(lane_fidelity_mode())lane_fidelity_fixture();\n        unsigned id=r->left_origin;")
edit(p,"            fprintf(f,\" %u %u %s\",src->n,page_count,token);",
       "            fprintf(f,\" %u %u %s\",src->n,page_count,token);\n            if(lane_fidelity_mode())fidelity=lane_fidelity(src,r->cmp.byte,r->cmp.a);")
edit(p,"            g_free(token);\n        }\n    }\n    fputc('\\n',f);",
       "            g_free(token);\n        }\n        if(lane_fidelity_mode())fprintf(f,\" %u\",fidelity);\n    }\n    fputc('\\n',f);")
