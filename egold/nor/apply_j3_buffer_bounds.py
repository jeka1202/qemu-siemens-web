#!/usr/bin/env python3
"""Intel J3A ordinary write-buffer bounds.

Intel 290667-011, Table 4 note 10, section 5.2 (printed pp.18,23):
https://web.mit.edu/6.111/www/s2004/NEWKIT/datasheets/28F128J3A.pdf#page=23
The x16 command accepts at most sixteen words; subsequent data addresses
must lie in the window declared by the first data address and count.
The generic model checks only the erase block. Correct ordinary programming
on the selected J3A profile. No changes to guest images, other devices,
individual device state, or protection settings.
"""
from pathlib import Path
import sys

def apply(root):
    p = root / "hw/block/cfi-flash/intel.c"
    s = p.read_text()
    a = """    CFIIntelBuffer *buffer_entry = NULL;
    if (offset < ip->buffer_end) {"""
    b = """    /* J3A section 5.2: all subsequent data writes must stay
     * inside the first data address plus the declared word count. */
    if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017 &&
        ip->buffer_index != 0) {
        uint32_t first = ip->buffer[0].offset;
        if (offset < first ||
            offset - first >= ip->buffer_size * sizeof(uint16_t)) {
            cfi_intel_buffer_abort(ip, offset);
            return;
        }
    }

""" + a
    if s.count(a) != 1:
        raise RuntimeError("Intel buffer address anchor")
    s = s.replace(a, b, 1)
    a = """                uint32_t words = (value & count_mask) + 1;
                ip->buffer_size = words;"""
    b = """                uint32_t words = (value & count_mask) + 1;
                /* Table 4 note 10: x16 J3A has a 16-word buffer. */
                if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017 &&
                    words > 16) {
                    cfi_intel_buffer_abort(ip, offset);
                    break;
                }
                ip->buffer_size = words;"""
    if s.count(a) != 1:
        raise RuntimeError("Intel buffer count anchor")
    p.write_text(s.replace(a, b, 1))

if __name__ == "__main__":
    apply(Path(sys.argv[1]))
