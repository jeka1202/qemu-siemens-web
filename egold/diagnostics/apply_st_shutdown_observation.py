#!/usr/bin/env python3
"""Observation only. Fixed ordinary command categories; no values,
addresses, identity or protection state. PMIC power-off reason only.
Not a hardware behavior change.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/intel.c";s=p.read_text()
    anchor="    bool valid_command = false;"
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+'''
    if (p->flash->vid==0x0020 && p->flash->pid[0]==0x0017 &&
        p->flash->algorithm!=P_ID_INTEL_PERFORMANCE && size==2 &&
        (value&0xff00) && g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0) {
        bool busy=cfi_flash_find_busy_part(p->flash)!=NULL;
        unsigned category=0;
        uint8_t low=value&0xff;
        if (busy || ip->wcycle==0) {
            switch(low) {
            case CFI_INTEL_CMD_READ_ARRAY:
            case CFI_INTEL_CMD_READ_STATUS_REGISTER:
            case CFI_INTEL_CMD_CLEAR_STATUS_REGISTER:
            case CFI_INTEL_CMD_PROGRAM_ERASE_SUSPEND:
                category=busy?2:1;break;
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP_ALTERNATE:
            case CFI_INTEL_CMD_WORD_PROGRAM_SETUP:
            case CFI_INTEL_CMD_BUFFERED_PROGRAM:
            case CFI_INTEL_CMD_BLOCK_ERASE_SETUP:
                if(!busy)category=3;
                break;
            default:break;
            }
        } else if(low==CFI_INTEL_CMD_CONFIRM &&
                  ((ip->wcycle==1 && ip->cmd==CFI_INTEL_CMD_BLOCK_ERASE_SETUP) ||
                   (ip->wcycle==3 && ip->cmd==CFI_INTEL_CMD_BUFFERED_PROGRAM))) {
            category=4;
        }
        if(category)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-st-command-phase category=%u\\n",category);
    }
''',1)
    p.write_text(s)
    p=root/"hw/pmic/d0950/d0950.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    assert s.count(a)==1
    if '#include "qemu/log.h"' not in s:s=s.replace(a,a+'\n#include "qemu/log.h"',1)
    a='    DEBUG_LOG(&s->dbg, "power-off, watchdog edge is %s\\n", reason);'
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if(g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-pmic-power-off category=%u\\n",
            g_strcmp0(reason,"early")==0?1:g_strcmp0(reason,"late")==0?2:0);
''',1)
    # Public D0950 WDOG pin transition timing only. This reports no
    # firmware registers, CPU addresses or memory content.
    a="    s->watchdog_level = level != 0;"
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if(g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0 &&
       (is_running || s->watchdog_level))
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-wdog-edge ns=%" PRId64 " interval_ns=%" PRId64 "\\n",
            now,is_running?now-s->watchdog_edge_ns:-1);
''',1)
    p.write_text(s)
    # Board C60/C55 candidate maps the public WA_DOG pin to P4.1.
    # Distinguish explicit latch writes from direction changes or reset.
    p=root/"hw/ifx16/port/port.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    assert s.count(a)==1
    if '#include "qemu/log.h"' not in s:s=s.replace(a,a+'\n#include "qemu/log.h"',1)
    a='#include "qemu/log.h"'
    if '#include "qemu/timer.h"' not in s:s=s.replace(a,a+'\n#include "qemu/timer.h"',1)
    a="    port_update_pins(p, index, &previous);"
    assert s.count(a)==1
    s=s.replace(a,'''
    if(index==4 && g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0){
        unsigned category=(((port->data^previous.data)&BIT(1))?1:0) |
                          (((port->direction^previous.direction)&BIT(1))?2:0);
        if(category)qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-wdog-gpio ns=%" PRId64 " category=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),category);
    }
'''+a,1)
    a="    memset(p->ports, 0, sizeof(p->ports));"
    assert s.count(a)==1
    s=s.replace(a,'''
    if(g_strcmp0(g_getenv("EGOLD_ST_SHUTDOWN_OBSERVE"),"1")==0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-pmic-wdog-gpio ns=%" PRId64 " category=4\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
'''+a,1)
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
