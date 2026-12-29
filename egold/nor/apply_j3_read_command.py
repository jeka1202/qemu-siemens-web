#!/usr/bin/env python3
"""Intel 28F640J3A read-mode command D15:8 don't-care in x16 mode.

Datasheet 290667-011, Table 4 note 6, p18:
https://web.mit.edu/6.111/www/labkit/datasheets/28F128J3A.pdf#page=18
Native 0.47 independent synthetic read-ID/query/read-array failed when upper
byte was nonzero. Original C55 also issues two ignored x16 ID commands.
Limit this patch to the documented J3A read/status command decoder and first
command cycle; no programming/protection data, lock state, other flash part,
watchdog, or guest source/image modification. A full write/erase command
conformance matrix is deliberately separate.
"""
from pathlib import Path
import sys

def apply(root):
    p=root/"hw/block/cfi-flash/intel.c"
    s=p.read_text()
    a="""static void cfi_intel_write(CFIFlashPart *p, uint32_t offset, uint64_t value, uint32_t size) {
    CFIIntelPart *ip = container_of(p, CFIIntelPart, parent);
    bool valid_command = false;
"""
    b=a+"""
    /* J3A x16 CUI command writes latch D7:0; the upper byte is
     * not significant. Scope to first-cycle read/status commands.
     * Never truncate a program-data or protection-data write. */
    if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017 &&
        size == 2 && ip->wcycle == 0) {
        switch (value & 0xff) {
        case CFI_INTEL_CMD_READ_ARRAY:
        case CFI_INTEL_CMD_READ_DEVICE_IDENTIFIER:
        case CFI_INTEL_CMD_CFI_QUERY:
        case CFI_INTEL_CMD_READ_STATUS_REGISTER:
        case CFI_INTEL_CMD_CLEAR_STATUS_REGISTER:
            value &= 0xff;
            break;
        default:
            break;
        }
    }
"""
    if s.count(a)!=1:raise RuntimeError("Pinned Intel command decoder anchor missing")
    p.write_text(s.replace(a,b,1))

if __name__=="__main__":
    apply(Path(sys.argv[1]))
