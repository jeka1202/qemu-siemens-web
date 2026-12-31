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
    # One public physical pin only: GPIO input/output, alternate mode, net level.
    a="static uint32_t port_read(Ifx16Module *module, uint32_t offset) {"
    b=r'''static void egold_p73_state(Pmb7850Port *p){
    static uint64_t counts[24];
    const PortState *port=&p->ports[7];
    if(g_strcmp0(g_getenv("EGOLD_C55_BOARD_OBSERVE"),"1")!=0)return;
    unsigned direction=extract32(port->direction,3,1);
    unsigned mux=port_get_function(port,3);
    int level=pin_pad_get_level(p->pads[7*PORT_PINS+3]);
    unsigned category=direction*12+mux*3+(level<0?0:level==0?1:2);
    uint64_t n=++counts[category];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-board-p73state ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),category,n);
}
'''+a
    assert s.count(a)==1
    s=s.replace(a,b,1)
    a="    Pmb7850Port *p = PMB7850_PORT(module);"
    # The preceding port read/write anchors are unique as a whole.
    r="    if(offset==PORT_DP8)egold_board_port_event(6);"+'\n'+a
    assert s.count(r)==1
    s=s.replace(r,r+"\n    if(offset==PORT_P7)egold_p73_state(p);",1)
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
    # Fixed public P7 bit-branch categories, emitted only at execution.
    p=root/"target/c166/helper.h";s=p.read_text()
    p.write_text(s+"\nDEF_HELPER_1(egold_p7_bit_test, void, i32)\n")
    p=root/"target/c166/op_helper.c";s=p.read_text()
    for inc in ('#include "qemu/log.h"','#include "qemu/timer.h"'):
        if inc not in s:s=s.replace('#include "qemu/osdep.h"','#include "qemu/osdep.h"\n'+inc,1)
    s+=r'''
void HELPER(egold_p7_bit_test)(uint32_t bit){
    static uint64_t counts[16];
    if(bit>=16 || g_strcmp0(g_getenv("EGOLD_C55_BOARD_OBSERVE"),"1")!=0)return;
    uint64_t n=++counts[bit];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-board-p7bit ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),bit,n);
}
'''
    p.write_text(s)
    p=root/"target/c166/translate.c";s=p.read_text()
    # Preserve the original return expression for the existing CPU diagnostic patch.
    a="static DisasCondition test_bit_operand(DisasContext *ctx, uint32_t bitoff, uint32_t bit, TCGCond cond) {"
    b=a+'''
    ShortOperand p7_probe=decode_bitoff(ctx,bitoff);
    if(!p7_probe.is_gpr && p7_probe.addr==0xffd0 && g_strcmp0(g_getenv("EGOLD_C55_BOARD_OBSERVE"),"1")==0)
        gen_helper_egold_p7_bit_test(tcg_constant_i32(bit));'''
    assert s.count(a)==1
    p.write_text(s.replace(a,b,1))
if __name__=="__main__":
    apply(Path(sys.argv[1]))
