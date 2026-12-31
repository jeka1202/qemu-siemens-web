#!/usr/bin/env python3
"""Read-only model instrumentation for the first ordinary buffered write.
No guest addresses, program values, security/protection data, or raw traces
are emitted. Tracks up to 16 ordinary target word offsets privately inside
the flash model, then exports only fixed invariant/count categories.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/cfi-flash.h";s=p.read_text()
    a="void cfi_flash_array_program(CFIFlashPart *p, uint32_t offset, uint32_t value, uint32_t size);"
    assert s.count(a)==1
    s=s.replace(a,a+'''
void egold_first_buffer_watch_target(CFIFlashPart *p,uint32_t offset);
void egold_first_buffer_watch_complete(CFIFlashPart *p);
''',1)
    p.write_text(s)
    p=root/"hw/block/cfi-flash/cfi-flash.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    assert s.count(a)==1
    if '#include "qemu/log.h"' not in s:s=s.replace(a,a+'\n#include "qemu/log.h"',1)
    a="void cfi_flash_array_program(CFIFlashPart *p, uint32_t offset, uint32_t value, uint32_t size) {"
    assert s.count(a)==1
    # Define bounded observer before the existing program implementation.
    s=s.replace(a,'''static CFIFlashPart *egold_verify_part;
static bool egold_verify_complete;
static uint32_t egold_verify_targets[16];
static unsigned egold_verify_count,egold_verify_committed,egold_verify_exact,
    egold_verify_impossible,egold_verify_bad_and,egold_verify_reads;
static uint32_t egold_verify_seen;
void egold_first_buffer_watch_target(CFIFlashPart *p,uint32_t offset){
    if(egold_verify_complete || egold_verify_count>=16)return;
    if(!egold_verify_part)egold_verify_part=p;
    if(egold_verify_part==p)
        egold_verify_targets[egold_verify_count++]=offset;
}
void egold_first_buffer_watch_complete(CFIFlashPart *p){
    if(egold_verify_part!=p || egold_verify_complete)return;
    egold_verify_complete=true;
    /* ST A x16 documented group4 alignment discriminator; no target export. */
    bool group4=egold_verify_count>0 && egold_verify_count%4==0 && !(egold_verify_targets[0]&7);
    for(unsigned i=1;i<egold_verify_count;i++)
        group4=group4 && egold_verify_targets[i]==egold_verify_targets[0]+2*i;
    qemu_log_mask(LOG_GUEST_ERROR,"egold-first-buffer-group4 compatible=%u\\n",(unsigned)group4);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-first-buffer-invariant targets=%u committed=%u exact=%u impossible=%u bad_and=%u\\n",
        egold_verify_count,egold_verify_committed,egold_verify_exact,
        egold_verify_impossible,egold_verify_bad_and);
}
static bool egold_verify_is_target(CFIFlashPart *p,uint32_t offset){
    if(egold_verify_part!=p || egold_verify_complete)return false;
    for(unsigned i=0;i<egold_verify_count;i++)
        if(offset==egold_verify_targets[i])return true;
    return false;
}
static void egold_verify_array_read(CFIFlashPart *p,uint32_t offset,uint32_t size){
    if(egold_verify_part!=p || !egold_verify_complete || egold_verify_reads>=64)return;
    bool hit=false;
    for(unsigned i=0;i<egold_verify_count;i++){
        uint32_t target=egold_verify_targets[i];
        if(offset<target+2 && target<offset+size){
            egold_verify_seen|=1u<<i;
            hit=true;
        }
    }
    egold_verify_reads++;
    unsigned coverage=ctpop32(egold_verify_seen);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-first-buffer-array-read category=%u coverage=%u\\n",(unsigned)hit,coverage);
}
'''+a+'''
    bool observe=egold_verify_is_target(p,offset) && size==2;
    uint16_t old=observe?(uint16_t)cfi_flash_array_read(p,offset,2):0;
''',1)
    a="    cfi_flash_array_changed(p, offset, size);\n}"
    assert s.count(a)==1
    s=s.replace(a,'''    if(observe){
        uint16_t after=lduw_le_p(data+offset);
        uint16_t requested=(uint16_t)value;
        egold_verify_committed++;
        egold_verify_exact+=(after==requested);
        egold_verify_impossible+=((old&requested)!=requested);
        egold_verify_bad_and+=(after!=(old&requested));
    }
'''+a,1)
    a="    uint32_t value = cfi_flash_array_read(p, offset, size);\n    bool needs_read_checks"
    assert s.count(a)==1
    s=s.replace(a,"    egold_verify_array_read(p,offset,size);\n"+a,1)
    p.write_text(s)
    p=root/"hw/block/cfi-flash/intel.c";s=p.read_text()
    a="    uint32_t words = ip->buffer_size;\n    cfi_intel_buffer_clear(ip);"
    assert s.count(a)==1
    s=s.replace(a,'''    uint32_t words = ip->buffer_size;
    if(!error && !egold_first_buffer_seen && egold_first_buffer_eligible(p) &&
       words>0 && words<=16){
        for(uint32_t i=0;i<words;i++)
            egold_first_buffer_watch_target(p,ip->buffer[i].offset);
    }
    cfi_intel_buffer_clear(ip);''',1)
    a="        egold_first_buffer_part=NULL;"
    assert s.count(a)==1
    s=s.replace(a,"        egold_first_buffer_watch_complete(p);\n"+a,1)
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
