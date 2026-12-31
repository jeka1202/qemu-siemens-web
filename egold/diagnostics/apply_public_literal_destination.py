#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe RAM destination of a single fixed public literal read.
No extra guest accesses, raw values, addresses, guest memory or stack output.
Tracks only observed translated CPU data loads/stores, no DMA or direct GPR writes.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"target/c166/helper.h";s=p.read_text()
p.write_text(s+"\nDEF_HELPER_3(egold_public_literal_store, void, i32, i32, i32)\n")
p=root/"target/c166/op_helper.c";s=p.read_text()
a="void HELPER(egold_public_literal_read)(uint32_t address,uint32_t width,uint32_t data)"
assert s.count(a)==1
s=s.replace(a,r'''
#define LITERAL_DEST_SIZE 14
typedef struct {
    MemoryRegion *region;
    hwaddr offset;
    uint64_t seq,call_seq;
    unsigned nesting;
    bool valid;
} LiteralDestination;
static LiteralDestination literal_destination[LITERAL_DEST_SIZE],literal_second[LITERAL_DEST_SIZE];
static uint64_t second_pending_seq,second_store_count,second_read_count,second_nonram_count;
static uint32_t second_pending_width,second_pending_indices[2],second_written,second_consumed;
static uint32_t second_reader_sites[64];
static unsigned second_site_count;
static uint64_t dest_pending_seq,dest_store_count,dest_read_count,dest_nonram_count;
static uint32_t dest_pending_bits,dest_pending_offset,dest_pending_width;
static uint32_t dest_write_coverage,dest_read_coverage;
static bool dest_active;
static uint32_t dest_reader_sites[64];
static unsigned dest_reader_site_count;
static uint64_t dest_current_call(void){
    for(int i=(int)literal_depth-1;i>=0;i--)
        if(literal_calls[i].nesting==literal_nesting)return literal_calls[i].seq;
    return 0;
}
static unsigned dest_call_relation(LiteralDestination *d){
    if(!d->call_seq)return 0;
    if(d->nesting!=literal_nesting)return 4;
    if(dest_current_call()==d->call_seq)return 1;
    for(int i=(int)literal_depth-1;i>=0;i--)
        if(literal_calls[i].nesting==literal_nesting&&literal_calls[i].seq==d->call_seq)return 2;
    return 3;
}
static const char dest_marker[]="Wrong Software";
static void literal_destination_report(unsigned event,uint64_t gap)
{
    unsigned current=0;
    bool contiguous=true;
    MemoryRegion *region=NULL;
    hwaddr base=0;
    for(unsigned i=0;i<LITERAL_DEST_SIZE;i++){
        LiteralDestination *d=&literal_destination[i];
        if(!d->valid)continue;
        current++;
        if(!region){region=d->region;base=d->offset-i;}
        else if(region!=d->region||d->offset!=base+i)contiguous=false;
    }
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-destination ns=%" PRId64 " event=%u stores=%" PRIu64 " reads=%" PRIu64 " other=%" PRIu64 " written=%u consumed=%u current=%u contiguous=%u gap=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,dest_store_count,dest_read_count,dest_nonram_count,
        ctpop32(dest_write_coverage),ctpop32(dest_read_coverage),current,(unsigned)(current==LITERAL_DEST_SIZE&&contiguous),gap);
}
static void literal_second_report(unsigned event,uint64_t gap)
{
    unsigned current=0;
    bool contiguous=true;
    MemoryRegion *region=NULL;
    hwaddr base=0;
    for(unsigned i=0;i<LITERAL_DEST_SIZE;i++){
        LiteralDestination *d=&literal_second[i];
        if(!d->valid)continue;
        current++;
        if(!region){region=d->region;base=d->offset-i;}
        else if(region!=d->region||d->offset!=base+i)contiguous=false;
    }
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-public-literal-second ns=%" PRId64 " event=%u stores=%" PRIu64 " reads=%" PRIu64 " other=%" PRIu64 " written=%u consumed=%u current=%u contiguous=%u gap=%" PRIu64 " class=%u form=%u sites=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),event,second_store_count,second_read_count,second_nonram_count,
        ctpop32(second_written),ctpop32(second_consumed),current,(unsigned)(current==LITERAL_DEST_SIZE&&contiguous),gap,
        literal_form_class,literal_form_kind,second_site_count);
}
static void literal_destination_load(uint32_t address,uint32_t width,uint32_t data)
{
    if(!dest_active||!dest_write_coverage)return;
    uint32_t bits=0,bits2=0,indices[2]={LITERAL_DEST_SIZE,LITERAL_DEST_SIZE};
    uint64_t gap=0,gap2=0;
    unsigned relation=0;
    {
        RCU_READ_LOCK_GUARD();
        for(unsigned n=0;n<width;n++){
            hwaddr xlat=0,len=1;
            MemoryRegion *mr=address_space_translate(&address_space_memory,address+n,
                &xlat,&len,false,MEMTXATTRS_UNSPECIFIED);
            for(unsigned i=0;i<LITERAL_DEST_SIZE;i++){
                LiteralDestination *d=&literal_destination[i];
                if(!d->valid||d->region!=mr||d->offset!=xlat||d->seq==literal_seq)continue;
                if(((data>>(8*n))&255)!=(uint8_t)dest_marker[i]){
                    d->valid=false;continue;
                }
                if(!bits)relation=dest_call_relation(d);
                indices[n]=i;
                bits|=1u<<i;
                if(!gap||literal_seq-d->seq<gap)gap=literal_seq-d->seq;
            }
            if(second_written)for(unsigned i=0;i<LITERAL_DEST_SIZE;i++){
                LiteralDestination *d=&literal_second[i];
                if(!d->valid||d->region!=mr||d->offset!=xlat||d->seq==literal_seq)continue;
                if(((data>>(8*n))&255)!=(uint8_t)dest_marker[i]){d->valid=false;continue;}
                bits2|=1u<<i;
                if(!gap2||literal_seq-d->seq<gap2)gap2=literal_seq-d->seq;
            }
        }
    }
    if(bits2){
        uint32_t old=second_consumed;
        second_consumed|=bits2;
        uint64_t count=++second_read_count;
        bool seen=false;
        for(unsigned i=0;i<second_site_count;i++)seen|=second_reader_sites[i]==literal_current_pc;
        if(!seen&&second_site_count<ARRAY_SIZE(second_reader_sites))second_reader_sites[second_site_count++]=literal_current_pc;
        if(count<=8||(count&(count-1))==0||old!=second_consumed)literal_second_report(2,gap2);
    }
    if(bits){
        if(literal_form_class==2){
            second_pending_seq=literal_seq;second_pending_width=width;
            second_pending_indices[0]=indices[0];second_pending_indices[1]=indices[1];
        }
        uint32_t old=dest_read_coverage;
        dest_read_coverage|=bits;
        uint64_t count=++dest_read_count;
        bool seen=false;
        for(unsigned i=0;i<dest_reader_site_count;i++)seen|=dest_reader_sites[i]==literal_current_pc;
        if(!seen&&dest_reader_site_count<ARRAY_SIZE(dest_reader_sites))
            dest_reader_sites[dest_reader_site_count++]=literal_current_pc;
        if(count<=8||(count&(count-1))==0||old!=dest_read_coverage){
            literal_destination_report(2,gap);
            qemu_log_mask(LOG_GUEST_ERROR,
               "egold-public-literal-consumer ns=%" PRId64 " class=%u form=%u sites=%u relation=%u\n",
               qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),literal_form_class,literal_form_kind,
               dest_reader_site_count,relation);
        }
    }
}
void HELPER(egold_public_literal_store)(uint32_t address,uint32_t width,uint32_t data)
{
    if(!dest_active||(width!=1&&width!=2))return;
    bool pending=dest_pending_seq==literal_seq&&dest_pending_width==width&&literal_form_kind==7;
    bool pending2=second_pending_seq==literal_seq&&second_pending_width==width&&literal_form_class==2;
    if(!pending&&!pending2&&!dest_write_coverage)return;
    uint32_t stored=0,stored2=0;
    bool other=false,other2=false;
    {
        RCU_READ_LOCK_GUARD();
        for(unsigned n=0;n<width;n++){
            hwaddr xlat=0,len=1;
            MemoryRegion *mr=address_space_translate(&address_space_memory,address+n,
                &xlat,&len,true,MEMTXATTRS_UNSPECIFIED);
            for(unsigned i=0;i<LITERAL_DEST_SIZE;i++){
                LiteralDestination *d=&literal_destination[i];
                if(d->valid&&d->region==mr&&d->offset==xlat)d->valid=false;
                d=&literal_second[i];
                if(d->valid&&d->region==mr&&d->offset==xlat)d->valid=false;
            }
            unsigned j=second_pending_indices[n];
            if(pending2&&j<LITERAL_DEST_SIZE&&((data>>(8*n))&255)==(uint8_t)dest_marker[j]){
                if(!mr||!memory_region_is_ram(mr)||memory_region_is_romd(mr))other2=true;
                else{
                    literal_second[j]=(LiteralDestination){mr,xlat,literal_seq,dest_current_call(),literal_nesting,true};
                    stored2|=1u<<j;
                }
            }
            unsigned i=dest_pending_offset+n;
            if(!pending||i>=LITERAL_DEST_SIZE||!(dest_pending_bits&(1u<<i)))continue;
            if(((data>>(8*n))&255)!=(uint8_t)dest_marker[i])continue;
            if(!mr||!memory_region_is_ram(mr)||memory_region_is_romd(mr)){other=true;continue;}
            literal_destination[i]=(LiteralDestination){mr,xlat,literal_seq,dest_current_call(),literal_nesting,true};
            stored|=1u<<i;
        }
    }
    if(stored){
        dest_write_coverage|=stored;dest_store_count++;
        literal_destination_report(1,0);
    }
    if(other){dest_nonram_count++;literal_destination_report(3,0);}
    if(stored2){second_written|=stored2;second_store_count++;literal_second_report(1,0);}
    if(other2){second_nonram_count++;literal_second_report(3,0);}
}
'''+a,1)
a="    if(!enabled||(width!=1&&width!=2)||address>=0x1000000)return;"
assert s.count(a)==1
s=s.replace(a,a+'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_DESTINATION"),"1")==0){
        dest_active=true;
        literal_destination_load(address,width,data);
    }''',1)
a="    coverage|=bits;"
assert s.count(a)==1
s=s.replace(a,a+'''
    if(dest_active&&bits&&literal_form_kind==7){
        dest_pending_seq=literal_seq;dest_pending_width=width;
        dest_pending_offset=offset-target;dest_pending_bits=bits;
    }''',1)
# The first matching byte may be high byte of a word that starts before target.
# unsigned wrap makes (offset-target)+n zero at that byte.
p.write_text(s)
p=root/"target/c166/translate.c";s=p.read_text()
def insert(a,b):
    global s
    assert s.count(a)==1
    s=s.replace(a,a+b,1)
insert("    tcg_gen_qemu_st_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));",'''
    if(g_strcmp0(g_getenv("EGOLD_LITERAL_DESTINATION"),"1")==0)
        gen_helper_egold_public_literal_store(addr,tcg_constant_i32(is_byte?1:2),value);''')
insert("        gen_helper_store_word(tcg_env, addr, value);",'''
        if(g_strcmp0(g_getenv("EGOLD_LITERAL_DESTINATION"),"1")==0)
            gen_helper_egold_public_literal_store(addr,tcg_constant_i32(2),value);''')
p.write_text(s)
