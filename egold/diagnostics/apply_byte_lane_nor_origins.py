#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Track ordinary-NOR origin relation to the fixed public literal and transit.

No guest values, offsets, protected contents or branch outcomes emitted.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
def after(path,a,b):edit(path,a,a+b)
p=root/"hw/block/cfi-flash/cfi-flash.c"
p.write_text(p.read_text()+r'''
unsigned egold_cfi_literal_relation(const MemoryRegion *mr,hwaddr part_offset,uint64_t literal_offset)
{
    Object *owner=memory_region_owner(mr);
    if(!owner || !object_dynamic_cast(owner,TYPE_CFI_FLASH))return 16;
    CFIFlashState *flash=CFI_FLASH(owner);
    for(uint32_t i=0;i<flash->parts_n;i++){
        CFIFlashPart *part=flash->parts[i];
        if(&part->mem!=mr)continue;
        if(!part->read_array)return 16;
        uint64_t off=(uint64_t)part->offset+part_offset;
        if(off>=literal_offset&&off-literal_offset<14)return 1;
        if((off>>12)==(literal_offset>>12))return 2;
        if((off>>16)==(literal_offset>>16))return 4;
        return 8;
    }
    return 16;
}
''')
p="target/c166/op_helper.c"
after(p,"int egold_cfi_observed_array_mode(const MemoryRegion *mr);",r'''
unsigned egold_cfi_literal_relation(const MemoryRegion *mr,hwaddr part_offset,uint64_t literal_offset);
enum { LM_EXACT=1, LM_PAGE=2, LM_SEGMENT=4, LM_OTHER=8, LM_UNCLASSIFIED=16,
       LM_RAM_TRANSIT=32, LM_ALU_TRANSIT=64 };
static unsigned lane_flag_origin[5];
static unsigned lane_origin_union(unsigned packed){
    return ((packed>>16)|(packed>>24))&255;
}
static unsigned lane_public_nor_relation(const MemoryRegion *mr,hwaddr off){
    static bool initialized,valid;
    static uint64_t marker;
    if(!initialized){
        initialized=true;
        const char *s=g_getenv("EGOLD_LITERAL_OFFSET");char *end=NULL;
        if(s&&*s){marker=g_ascii_strtoull(s,&end,10);
            valid=end&&!*end&&marker<=0x800000-14;}
    }
    return valid?egold_cfi_literal_relation(mr,off,marker):LM_UNCLASSIFIED;
}
''')
edit(p,"typedef struct { uint8_t tags[LANE_PAGE_BYTES],valid[LANE_PAGE_BYTES/8]; } LaneBytePage;",
     "typedef struct { uint8_t tags[LANE_PAGE_BYTES],origin[LANE_PAGE_BYTES],valid[LANE_PAGE_BYTES/8]; } LaneBytePage;")
edit(p,"        return page->tags[offset];",
     "        return page->tags[offset]|((unsigned)page->origin[offset]<<16);")
after(p,"    page->tags[offset]=tag&255;","\n    page->origin[offset]=(tag>>16)&255;")
after(p,"                tag=LANE_NOR|(mode==0?LANE_NOR_NONARRAY:mode<0?LANE_UNKNOWN:0);",
      "\n                tag|=(mode==1?lane_public_nor_relation(mr,off):LM_UNCLASSIFIED)<<16;")
edit(p,"        packed|=(tag&255)<<(8*n);","        packed|=(tag&0x00ff00ffu)<<(8*n);")
edit(p,"""        if(mr && memory_region_is_ram(mr) && !memory_region_is_romd(mr))
            lane_put((uint8_t *)memory_region_get_ram_ptr(mr)+off,
                (tag>>(8*n))|(width==1?LANE_BYTE:0));""",r'''        if(mr && memory_region_is_ram(mr) && !memory_region_is_romd(mr)){
            unsigned t=(tag>>(8*n))|(width==1?LANE_BYTE:0);
            if(t&LANE_NOR)t|=LM_RAM_TRANSIT<<16;
            lane_put((uint8_t *)memory_region_get_ram_ptr(mr)+off,t);
        }''')
edit(p,"    if(mode&2) tag|=lane_flags[3]|lane_flags[1];\n    return (mode&1)?tag:tag*257;",r'''    unsigned meta=lane_origin_union(a|b);
    if(mode&2){
        tag|=lane_flags[3]|lane_flags[1];
        meta|=lane_flag_origin[3]|lane_flag_origin[1];
    }
    if(tag&LANE_NOR)meta|=LM_ALU_TRANSIT;
    return (mode&1)?(tag|(meta<<16)):(tag*257u|meta*0x01010000u);''')
edit(p,"    unsigned t=(a&255)|LANE_BYTE;",
     "    unsigned t=(a&0x00ff00ffu)|LANE_BYTE;")
after(p,"    for(unsigned i=0;i<5;i++) if(mask&(1u<<i)) lane_flags[i]=t;",
      "\n    for(unsigned i=0;i<5;i++)if(mask&(1u<<i))lane_flag_origin[i]=lane_origin_union(tag);")
edit(p,"    return lane_union(tag)*257;",
     "    unsigned meta=lane_origin_union(tag);if(lane_union(tag)&LANE_NOR)meta|=LM_ALU_TRANSIT;\n    return lane_union(tag)*257u|meta*0x01010000u;")
edit(p,"    return bit<16?(x>>(8*(bit/8)))&255:LANE_UNKNOWN;",
     "    return bit<16?(x>>(8*(bit/8)))&0x00ff00ffu:LANE_UNKNOWN;")
edit(p,"    return bit<16?x|((y&255)<<(8*(bit/8))):LANE_UNKNOWN*257;",
     "    return bit<16?x|((y&0x00ff00ffu)<<(8*(bit/8))):LANE_UNKNOWN*257;")
edit(p,"    return lane_union(a|b);","    return lane_union(a|b)|(lane_origin_union(a|b)<<16);")
f=root/p;s=f.read_text()
def local_edit(name,a,b):
    global s
    st=s.index("void "+name+"(");en=s.index("\n}",st)
    body=s[st:en];assert body.count(a)==1,(name,a,body.count(a))
    s=s[:st]+body.replace(a,b,1)+s[en:]
for name in ("egold_lane_native_restore_psw","egold_lane_native_flags_unknown"):
    local_edit(name,"    lane_meta_unknown(31);","    lane_meta_unknown(31);\n    memset(lane_flag_origin,0,sizeof(lane_flag_origin));")
local_edit("egold_lane_native_reset","    memset(lane_flags,0,sizeof(lane_flags));",
           "    memset(lane_flags,0,sizeof(lane_flags));\n    memset(lane_flag_origin,0,sizeof(lane_flag_origin));")
f.write_text(s)
after(p,"static unsigned lane_left_kind[5],lane_right_kind[5];",
      "\nstatic unsigned lane_left_origin[5],lane_right_origin[5];")
after(p,"        lane_left_kind[i]=lane_right_kind[i]=16;",
      "\n        lane_left_origin[i]=lane_right_origin[i]=0;")
after(p,"        lane_left[i]=lane_union(left);lane_right[i]=lane_union(right);",
      "\n        lane_left_origin[i]=lane_origin_union(left);lane_right_origin[i]=lane_origin_union(right);")
edit(p,"static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk);",
     "static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk,unsigned lm,unsigned rm);")
edit(p,"        unsigned forms=0,left=0,right=0,lk=0,rk=0;",
     "        unsigned forms=0,left=0,right=0,lk=0,rk=0,lm=0,rm=0;")
after(p,"            lk|=lane_left_kind[i];rk|=lane_right_kind[i];",
      "\n            lm|=lane_left_origin[i];rm|=lane_right_origin[i];")
edit(p,"        lane_control_condition(sources&255,mask,forms,left,right,lk,rk);",
     "        lane_control_condition(sources&255,mask,forms,left,right,lk,rk,lm,rm);")
edit(p,"    if(lane_control_enabled())lane_control_condition(sources&255,0,LF_BIT,sources&255,0,16,0);",
     "    if(lane_control_enabled())lane_control_condition(sources&255,0,LF_BIT,sources&255,0,16,0,lane_origin_union(tag),0);")
edit(p,"    for(unsigned i=0;i<5;i++){lane_forms[i]=LF_CONSTANT;lane_left[i]=lane_right[i]=0;lane_left_kind[i]=lane_right_kind[i]=0;}",
     "    for(unsigned i=0;i<5;i++){lane_forms[i]=LF_CONSTANT;lane_left[i]=lane_right[i]=0;lane_left_kind[i]=lane_right_kind[i]=0;lane_left_origin[i]=lane_right_origin[i]=0;}")
edit(p,"    unsigned kind,tag,flags,forms,left,right,left_kind,right_kind;",
     "    unsigned kind,tag,flags,forms,left,right,left_kind,right_kind,left_origin,right_origin;")
after(p,"static unsigned lane_condition_lk,lane_condition_rk,lane_pending_lk,lane_pending_rk;",
      "\nstatic unsigned lane_condition_lm,lane_condition_rm,lane_pending_lm,lane_pending_rm;")
edit(p,"static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk)\n{",
     "static void lane_control_condition(unsigned tag,unsigned flags,unsigned forms,unsigned left,unsigned right,unsigned lk,unsigned rk,unsigned lm,unsigned rm)\n{")
after(p,"    lane_condition_lk=lk;lane_condition_rk=rk;",
      "\n    lane_condition_lm=lm;lane_condition_rm=rm;")
edit(p,"        .left_kind=known?lane_condition_lk:16,.right_kind=known?lane_condition_rk:16,.created=literal_seq});",
     "        .left_kind=known?lane_condition_lk:16,.right_kind=known?lane_condition_rk:16,\n        .left_origin=known?lane_condition_lm:0,.right_origin=known?lane_condition_rm:0,.created=literal_seq});")
after(p,"    lane_pending_lk=known?lane_condition_lk:16;lane_pending_rk=known?lane_condition_rk:16;",
      "\n    lane_pending_lm=known?lane_condition_lm:0;lane_pending_rm=known?lane_condition_rm:0;")
edit(p,"        .left_kind=lane_pending_lk,.right_kind=lane_pending_rk,.created=literal_seq});",
     "        .left_kind=lane_pending_lk,.right_kind=lane_pending_rk,\n        .left_origin=lane_pending_lm,.right_origin=lane_pending_rm,.created=literal_seq});")
after(p,"                lane_age_bin(literal_seq-r->created),lane_span_bin(r));",r'''
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-lane-candidate-origin ns=%" PRId64 " event=%u rank=%u kind=%u classes=%u left_origin=%u right_origin=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),lane_control_reports,
                lane_frame_rank(r->frame),r->kind-1,r->tag&255,
                r->left_origin&255,r->right_origin&255);
''')
