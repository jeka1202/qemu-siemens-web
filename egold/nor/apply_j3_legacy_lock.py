#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ordinary Intel J3A block-lock command behavior (not OTP/protection register).
Datasheet 290667-011 sections 7.1–7.2 and Table 18 pp.26,40:
https://web.mit.edu/6.111/www/labkit/datasheets/28F128J3A.pdf
The generic Intel model only implements instantaneous locks, not legacy
J3A per-block set/global clear or WSM timing. Keep initial ordinary
state as before; no assumed device-specific lock map, OTP or security data.
Guest commands alone drive the ordinary volatile-in-emulator latch model;
completed modeled lock state survives resets of the running chip object.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/block/cfi-flash/intel.c"
s=p.read_text()
def replace(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b,1)
replace("    uint16_t end_status;\n};","    uint16_t end_status;\n    uint8_t j3_lock_pending;\n    uint32_t j3_lock_block;\n};")
replace("static void cfi_intel_operation_finished(CFIFlashPart *p, const CFIFlashOperation *op, bool is_failed) {",'''static bool is_j3_legacy_lock(const CFIFlashState *flash){
    return flash->vid==0x0089&&flash->pid[0]==0x0017;
}
static void j3_lock_event(unsigned category){
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-j3-lock ns=%" PRId64 " category=%u\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),category);
}
static void cfi_intel_operation_finished(CFIFlashPart *p, const CFIFlashOperation *op, bool is_failed) {''')
replace("    ip->status |= CFI_INTEL_STATUS_READY | ip->end_status;",'''    if(ip->j3_lock_pending){
        if(!is_failed){
            if(ip->j3_lock_pending==1)p->blocks[ip->j3_lock_block].protected=true;
            else if(ip->j3_lock_pending==2){
                for(uint32_t i=0;i<p->flash->parts_n;i++){
                    CFIFlashPart *part=p->flash->parts[i];
                    for(uint32_t j=0;j<part->blocks_n;j++)
                        part->blocks[j].protected=false;
                }
            }
            j3_lock_event(ip->j3_lock_pending+2);
        }
        if(is_failed)ip->status|=ip->j3_lock_pending==1?CFI_INTEL_STATUS_PROGRAM_ERROR:CFI_INTEL_STATUS_BLOCK_ERASE_ERROR;
        ip->j3_lock_pending=0;
        ip->status|=CFI_INTEL_STATUS_READY;
        return; /* not an ordinary array-program completion */
    }
    ip->status |= CFI_INTEL_STATUS_READY | ip->end_status;''')
replace("""    CFIIntelState *chip_state = flash->cmdset_state;

    uint16_t configuration = (offset >> 1) & CFI_INTEL_CONFIGURATION_MASK;""",'''    CFIIntelState *chip_state = flash->cmdset_state;

    /* Ordinary J3A legacy locks, not the separate protection register.
     * Set a single block, or perform a global clear after an explicit
     * guest command. Only commit after the typical WSM interval. */
    if(is_j3_legacy_lock(flash)){
        value&=0xff;
        if(p->program.is_suspended||p->erase.is_suspended||
           (value!=CFI_INTEL_CMD_BLOCK_LOCK_CONFIRM&&value!=CFI_INTEL_CMD_CONFIRM)){
            cfi_intel_sequence_error(ip);j3_lock_event(5);return true;
        }
        if(value==CFI_INTEL_CMD_BLOCK_LOCK_CONFIRM){
            CFIFlashBlock *blk=cfi_flash_part_find_block(p,offset);
            ip->j3_lock_block=blk-p->blocks;ip->j3_lock_pending=1;
        }else ip->j3_lock_pending=2;
        ip->cmd=CFI_INTEL_CMD_READ_STATUS_REGISTER;ip->wcycle=0;
        cfi_intel_start_operation(ip,&p->program,
            ip->j3_lock_pending==1?64000:500000000);
        ip->can_suspend=false;
        j3_lock_event(ip->j3_lock_pending);
        return true;
    }

    uint16_t configuration = (offset >> 1) & CFI_INTEL_CONFIGURATION_MASK;''')
replace("    if (cfi_flash_find_busy_part(p->flash)) {\n        cfi_intel_write_while_busy(ip, offset, value);",'''    if(is_j3_legacy_lock(p->flash)&&size==2&&ip->wcycle==0&&
       !cfi_flash_find_busy_part(p->flash)&&(value&0xff)==CFI_INTEL_CMD_BLOCK_LOCK_SETUP)
        value&=0xff;
    if (cfi_flash_find_busy_part(p->flash)) {
        cfi_intel_write_while_busy(ip, offset, value);''')
replace("        ip->status = CFI_INTEL_STATUS_READY;\n        for (uint32_t j = 0; j < p->blocks_n; j++) {",'''        ip->status = CFI_INTEL_STATUS_READY;
        ip->j3_lock_pending=0;
        for (uint32_t j = 0; j < p->blocks_n; j++) {
            if(is_j3_legacy_lock(flash))continue;''')
p.write_text(s)
