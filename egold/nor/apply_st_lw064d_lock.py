#!/usr/bin/env python3
"""ST M58LW064D ordinary block protect/unprotect (not OTP).
Datasheet pp15-17, table9 p19: 60/01 one block, 60/D0 all blocks,
18us/750ms typical, only 70 accepted during operation, nonvolatile bits.
https://media.digikey.com/pdf/Data%20Sheets/ST%20Microelectronics%20PDFS/M58LW064D.pdf#page=16
This extends the already applied J3A ordinary WSM latch. No assumed
factory lock state, no protected register data or firmware alteration.
Only explicit emulated guest commands affect the ordinary state.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/intel.c"
    s=p.read_text()
    def replace(a,b):
        nonlocal s
        if s.count(a)!=1:raise RuntimeError("ST lock anchor "+a)
        s=s.replace(a,b,1)
    replace("static bool is_j3_legacy_lock(const CFIFlashState *flash){",'''static bool st_d_lock_profile(const CFIFlashState *flash){
    return flash->vid==0x0020 && flash->pid[0]==0x0017 &&
           flash->algorithm!=P_ID_INTEL_PERFORMANCE;
}
static bool is_st_legacy_lock(const CFIFlashState *flash){
    return st_d_lock_profile(flash) &&
           g_strcmp0(g_getenv("EGOLD_ST_LW064D_LOCK"),"1")==0;
}
static void st_lock_event(unsigned category){
    qemu_log_mask(LOG_GUEST_ERROR,"egold-st-lock category=%u\\n",category);
}
static bool is_j3_legacy_lock(const CFIFlashState *flash){''')
    replace("            j3_lock_event(ip->j3_lock_pending+2);",'''            if(is_st_legacy_lock(p->flash))st_lock_event(ip->j3_lock_pending+2);
            else j3_lock_event(ip->j3_lock_pending+2);''')
    replace("    if(is_j3_legacy_lock(flash)){\n        value&=0xff;",'''    /* Observe ordinary commands even in the old control, without
     * emitting block addresses, data, or any other security fields. */
    if(st_d_lock_profile(flash)){
        if(value==CFI_INTEL_CMD_BLOCK_LOCK_CONFIRM)st_lock_event(0);
        if(value==CFI_INTEL_CMD_CONFIRM)st_lock_event(6);
    }
    if(is_j3_legacy_lock(flash)||is_st_legacy_lock(flash)){
        bool st=is_st_legacy_lock(flash);
        if(!st)value&=0xff;''')
    replace("            cfi_intel_sequence_error(ip);j3_lock_event(5);return true;",'''            cfi_intel_sequence_error(ip);
            if(st)st_lock_event(5);else j3_lock_event(5);
            return true;''')
    replace("            ip->j3_lock_pending==1?64000:500000000);",'''            st?(ip->j3_lock_pending==1?18000:750000000):
               (ip->j3_lock_pending==1?64000:500000000));''')
    replace("        j3_lock_event(ip->j3_lock_pending);",'''        if(st)st_lock_event(ip->j3_lock_pending);
        else j3_lock_event(ip->j3_lock_pending);''')
    replace("    if (cfi_flash_find_busy_part(p->flash)) {\n        cfi_intel_write_while_busy(ip, offset, value);",'''    if (cfi_flash_find_busy_part(p->flash)) {
        if(is_st_legacy_lock(p->flash) && ip->j3_lock_pending){
            /* ST p16: accept only read status while protect/unprotect active. */
            if(value==CFI_INTEL_CMD_READ_STATUS_REGISTER)
                ip->cmd=CFI_INTEL_CMD_READ_STATUS_REGISTER;
            else st_lock_event(7);
            p->read_array=false;
            return;
        }
        cfi_intel_write_while_busy(ip, offset, value);''')
    replace("            if(is_j3_legacy_lock(flash))continue;",'''            if(is_j3_legacy_lock(flash)||is_st_legacy_lock(flash))continue;''')
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
