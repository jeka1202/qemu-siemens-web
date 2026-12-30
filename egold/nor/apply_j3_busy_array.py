#!/usr/bin/env python3
"""Intel 28F640J3A: ignore Read Array while unsuspended program/erase busy.

Intel 290667-011, sec.4.1, printed p19:
https://web.mit.edu/6.111/www/s2004/NEWKIT/datasheets/28F128J3A.pdf#page=19
The device does not recognize Read Array during active WSM operations.
The upstream generic busy path follows Intel L18 and switches to array.
Scope only to documented 0x0089/0x0017 J3A candidate; leave normal,
suspended and other-device paths untouched. No guest modifications or
protected data. This is a hardware conformity fix, not proven C55 cause.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/intel.c"
    s=p.read_text()
    fn="static void cfi_intel_write_while_busy(CFIIntelPart *ip, uint32_t offset, uint64_t value) {"
    if s.count(fn)!=1:raise RuntimeError("busy decoder anchor")
    start=s.index(fn);end=s.index("\n}\n",start)
    section=s[start:end]
    old="""        case CFI_INTEL_CMD_READ_ARRAY:
            ip->cmd = 0;
            break;"""
    if section.count(old)!=1:raise RuntimeError("read array anchor")
    section=section.replace(old,"""        case CFI_INTEL_CMD_READ_ARRAY:
            /* J3A sec.4.1: the active WSM ignores this command
             * until completion or suspend. Keep current read mode. */
            if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017)
                break;
            ip->cmd = 0;
            break;""",1)
    p.write_text(s[:start]+section+s[end:])
if __name__=="__main__":
    apply(Path(sys.argv[1]))
