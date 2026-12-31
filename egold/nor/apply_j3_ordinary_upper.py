#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Intel J3A table 4 note6: D15:8 don't care on x16 command writes.
Apply to ordinary array command phases, never to actual data, protection,
lock, count argument, or per-device identity. No firmware edits."""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/block/cfi-flash/intel.c"
s=p.read_text()
a='#include "qemu/timer.h"'
assert s.count(a)==1
s=s.replace(a,a+'\n#include "qemu/log.h"',1)
a="    bool valid_command = false;"
assert s.count(a)==1
s=s.replace(a,a+"""
    if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017 &&
        size == 2 && (value & 0xff00)) {
        bool busy = cfi_flash_find_busy_part(p->flash) != NULL;
        unsigned phase = 0;
        uint8_t low = value & 0xff;
        if (busy || ip->wcycle == 0) {
            switch (low) {
            case CFI_INTEL_CMD_READ_ARRAY:
            case CFI_INTEL_CMD_READ_STATUS_REGISTER:
            case CFI_INTEL_CMD_CLEAR_STATUS_REGISTER:
            case CFI_INTEL_CMD_READ_DEVICE_IDENTIFIER:
            case CFI_INTEL_CMD_CFI_QUERY:
            case CFI_INTEL_CMD_PROGRAM_ERASE_SUSPEND:
            case CFI_INTEL_CMD_CONFIRM:
                phase = busy ? 3 : 1;
                break;
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP_ALTERNATE:
            case CFI_INTEL_CMD_PROGRAM_SETUP:
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP:
            case CFI_INTEL_CMD_BUFFERED_PROGRAM:
            case CFI_INTEL_CMD_BUFFER_PROGRAM:
            case CFI_INTEL_CMD_BLOCK_ERASE_SETUP:
                if (!busy) phase = 1;
                break;
            default:break;
            }
        } else if (low == CFI_INTEL_CMD_CONFIRM &&
                   ((ip->wcycle == 1 && ip->cmd == CFI_INTEL_CMD_BLOCK_ERASE_SETUP) ||
                    (ip->wcycle == 3 && (ip->cmd == CFI_INTEL_CMD_BUFFER_PROGRAM ||
                                        ip->cmd == CFI_INTEL_CMD_BUFFERED_PROGRAM)))) {
            phase = 2;
        }
        if (phase) {
            /* Only a hardware-command category, no offset or data emitted. */
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-j3-upper: ns=%" PRId64 " phase=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), phase);
            value = low;
        }
    }
""",1)
p.write_text(s)
