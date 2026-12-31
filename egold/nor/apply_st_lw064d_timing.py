#!/usr/bin/env python3
"""M58LW064D datasheet Table 9: typical full 16-word buffer 192us.
https://media.digikey.com/pdf/Data%20Sheets/ST%20Microelectronics%20PDFS/M58LW064D.pdf#page=19
CFI table still reports its specified coarse 2^8 us. Candidate keeps
the upstream generic sqrt(fill) interpolation and wear variation; its
partial-fill timing is an explicit unverified hypothesis, not measured.
No firmware/write-data/protection changes. Fixed first-buffer statistics.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/operation.c";s=p.read_text()
    a="    int64_t buffer_ns = flash->buffer_program_typical_us * sqrt(fill) * SCALE_US;"
    assert s.count(a)==1
    s=s.replace(a,'''    uint32_t typical_buffer_us=flash->buffer_program_typical_us;
    if(flash->vid==0x0020 && flash->pid[0]==0x0017 &&
       flash->algorithm==P_ID_INTEL_EXT &&
       g_strcmp0(g_getenv("EGOLD_ST_LW064D_T192"),"1")==0)
        typical_buffer_us=192;
    int64_t buffer_ns=typical_buffer_us * sqrt(fill) * SCALE_US;''',1)
    p.write_text(s)
    p=root/"hw/block/cfi-flash/intel.c";s=p.read_text()
    a="static void cfi_intel_operation_finished(CFIFlashPart *p, const CFIFlashOperation *op, bool is_failed) {"
    assert s.count(a)==1
    s=s.replace(a,'''/* Exact first ordinary buffered operation only; no guest target/data. */
static CFIFlashPart *egold_first_buffer_part;
static bool egold_first_buffer_seen;
static CFIFlashPart *egold_after_buffer_part;
static unsigned egold_after_buffer_count,egold_before_buffer_count;
static void egold_after_buffer_event(CFIFlashPart *p,unsigned category){
    if(egold_after_buffer_part!=p || egold_after_buffer_count>=32)return;
    qemu_log_mask(LOG_GUEST_ERROR,"egold-after-first-buffer category=%u\\n",category);
    egold_after_buffer_count++;
}
static int64_t egold_first_buffer_start,egold_first_buffer_last_busy;
static uint64_t egold_first_buffer_polls;
static bool egold_first_buffer_eligible(CFIFlashPart *p){
    return g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0 &&
       p->flash->pid[0]==0x0017 &&
       (p->flash->vid==0x0020 || p->flash->vid==0x0089);
}
static void egold_before_buffer_event(CFIFlashPart *p,unsigned category){
    if(egold_first_buffer_seen || !egold_first_buffer_eligible(p) || egold_before_buffer_count>=64)return;
    qemu_log_mask(LOG_GUEST_ERROR,"egold-before-first-buffer category=%u\\n",category);
    egold_before_buffer_count++;
}
'''+a+'''
    if(egold_first_buffer_part==p && op==&p->program){
        int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-first-buffer-complete polls=%" PRIu64 " duration_ns=%" PRId64 " last_busy_gap_ns=%" PRId64 "\\n",
            egold_first_buffer_polls,now-egold_first_buffer_start,
            egold_first_buffer_last_busy<0?-1:now-egold_first_buffer_last_busy);
        egold_first_buffer_part=NULL;
        egold_after_buffer_part=p;egold_after_buffer_count=0;
    }
''',1)
    a="    cfi_intel_start_operation(ip, &p->program, cfi_flash_program_ns(p->flash, words));"
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if(!egold_first_buffer_seen && egold_first_buffer_eligible(p)){
        egold_first_buffer_seen=true;egold_first_buffer_part=p;
        egold_first_buffer_start=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        egold_first_buffer_last_busy=-1;egold_first_buffer_polls=0;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-first-buffer-start words=%u planned_ns=%" PRId64 "\\n",
            words,p->operation_end_ns-egold_first_buffer_start);
    }''',1)
    a="            value = cfi_intel_status(ip);"
    assert s.count(a)==1
    s=s.replace(a,a+'''
            unsigned category=(value&CFI_INTEL_STATUS_ERRORS)?2:(value&CFI_INTEL_STATUS_READY)?0:1;
            egold_after_buffer_event(p,category);
            egold_before_buffer_event(p,category);
            if(egold_first_buffer_part==p && !(value&CFI_INTEL_STATUS_READY)){
                egold_first_buffer_polls++;
                egold_first_buffer_last_busy=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            }''',1)
    a="    bool valid_command = false;"
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if(egold_after_buffer_part==p || (!egold_first_buffer_seen && egold_first_buffer_eligible(p))){
        unsigned category=9; /* other command phase; never emit argument */
        if(ip->wcycle==0 && !cfi_flash_find_busy_part(p->flash)){
            switch(value){
            case CFI_INTEL_CMD_READ_ARRAY:category=3;break;
            case CFI_INTEL_CMD_READ_STATUS_REGISTER:category=4;break;
            case CFI_INTEL_CMD_CLEAR_STATUS_REGISTER:category=5;break;
            case CFI_INTEL_CMD_READ_DEVICE_IDENTIFIER:category=6;break;
            case CFI_INTEL_CMD_CFI_QUERY:category=10;break;
            case CFI_INTEL_CMD_BLOCK_LOCK_SETUP:category=11;break;
            case 0xb8:category=13;break; /* documented STS configuration */
            case CFI_INTEL_CMD_PROGRAM_ERASE_SUSPEND:category=14;break;
            case CFI_INTEL_CMD_CONFIRM:category=15;break;
            case 0xf0:category=16;break; /* AMD-style reset request */
            case 0:category=17;break;
            case CFI_INTEL_CMD_BLOCK_ERASE_SETUP:category=18;break;
            case CFI_INTEL_CMD_BUFFERED_PROGRAM:
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP:
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP_ALTERNATE:category=7;break;
            default:category=8;break;
            }
        } else if(ip->wcycle==1 && ip->cmd==CFI_INTEL_CMD_BLOCK_LOCK_SETUP &&
                  value==CFI_INTEL_CMD_SET_CONFIGURATION_REGISTER_CONFIRM){
            category=12; /* public burst/configuration confirm, no address */
        }
        egold_after_buffer_event(p,category);
        egold_before_buffer_event(p,category);
    }
''',1)
    a="    if (cfi_flash_query_read(p, index, &value)) {"
    assert s.count(a)==1
    s=s.replace(a,a+"\n        egold_before_buffer_event(p,19);",1)
    a="        egold_nor_query_class(p,index<=0x30?2:3);\n        return value;\n    }"
    assert s.count(a)==1
    # Broad other query-register access, never index or returned value.
    s=s.replace(a,a+'''
    egold_before_buffer_event(p,
        (index==CFI_INTEL_ID_MANUFACTURER_CODE || index==CFI_INTEL_ID_DEVICE_CODE)?19:20);
''',1)
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
