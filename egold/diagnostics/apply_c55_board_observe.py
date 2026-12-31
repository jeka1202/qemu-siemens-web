#!/usr/bin/env python3
"""Read-only bounded C55 board-interface categories; no addresses or values.
Only fixed public port/keypad register classes, counts and virtual timing.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/ifx16/port/port.c";s=p.read_text()
    a="static uint32_t port_read(Ifx16Module *module, uint32_t offset) {"
    assert s.count(a)==1
    s=s.replace(a,'''static void egold_board_port_event(unsigned cat){
    static uint64_t counts[9];
    if(g_strcmp0(g_getenv("EGOLD_C55_BOARD_OBSERVE"),"1")!=0)return;
    uint64_t n=++counts[cat];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-board-port ns=%" PRId64 " category=%u count=%" PRIu64 "\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
'''+a+'''
    if(offset==PORT_P3)egold_board_port_event(0);
    if(offset==PORT_P4)egold_board_port_event(1);
    if(offset==PORT_P6)egold_board_port_event(2);
    if(offset==PORT_P7)egold_board_port_event(3);
    if(offset==PORT_P8)egold_board_port_event(4);
    if(offset==PORT_DP7)egold_board_port_event(5);
    if(offset==PORT_DP8)egold_board_port_event(6);''',1)
    a="static void port_write(Ifx16Module *module, uint32_t offset, uint32_t value) {"
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if(offset==PORT_P7)egold_board_port_event(7);
    if(offset==PORT_DP7)egold_board_port_event(8);''',1)
    p.write_text(s)
    p=root/"hw/ifx16/keypad/pmb7850_keypad.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    assert s.count(a)==1
    s=s.replace(a,a+'\n#include "qemu/log.h"\n#include "qemu/timer.h"',1)
    a="static uint32_t keypad_read(Ifx16Module *module,uint32_t offset) {"
    assert s.count(a)==1
    s=s.replace(a,'''static void egold_board_keypad_event(unsigned cat){
    static uint64_t counts[6];
    if(g_strcmp0(g_getenv("EGOLD_C55_BOARD_OBSERVE"),"1")!=0)return;
    uint64_t n=++counts[cat];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-board-keypad ns=%" PRId64 " category=%u count=%" PRIu64 "\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
'''+a,1)
    a="    if (offset==KBDINP)return s->power_key?0x000d:0x000f;"
    assert s.count(a)==1
    s=s.replace(a,'''    if (offset==KBDINP){
        egold_board_keypad_event(s->power_key?0:1);
        return s->power_key?0x000d:0x000f;
    }''',1)
    a="    if (offset==KBDOUT)return s->output;"
    assert s.count(a)==1
    s=s.replace(a,"    if (offset==KBDOUT){egold_board_keypad_event(2);return s->output;}",1)
    a="    if (offset==KBDOUT)s->output=value&0x3f;"
    assert s.count(a)==1
    s=s.replace(a,'''    if (offset==KBDOUT){
        s->output=value&0x3f;
        egold_board_keypad_event(s->output==0?3:s->output==0x3f?4:5);
    }''',1)
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
