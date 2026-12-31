#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Backport upstream PMB7850 TXD gate removal 146fafa39404027cbfaf386d5c55ca4a129bb690.
Keep the pinned source's asc.c name and the existing pin multiplexer.
No firmware changes or serial payload logging.
"""
from pathlib import Path
import re,sys
root=Path(sys.argv[1])
def edit(name,pairs):
    p=root/name;s=p.read_text()
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError((name,a,s.count(a)))
        s=s.replace(a,b,1)
    p.write_text(s)
edit("hw/ifx/usart/asc.c",[
    ("static void asc_select_txd(void *opaque, int _n, int level) {\n    IFX_USART_KERNEL(opaque)->is_txd_selected = level != 0;\n}\n\n",""),
    ('    qdev_init_gpio_in_named(dev, asc_select_txd, "TXD_EN", 1);\n',""),
])
edit("hw/ifx/usart/usart-kernel.c",[
    ("if (usart_is_echo_active(p) && p->is_txd_selected)","if (usart_is_echo_active(p))"),
    ("p->is_tx_on_line = (p->con & USART_CON_LB) == 0 && p->is_txd_selected;","p->is_tx_on_line = (p->con & USART_CON_LB) == 0;"),
    ("    p->is_txd_selected = true;\n",""),
    ("        VMSTATE_BOOL(is_txd_selected, IfxUsartKernel),\n",""),
    ("    .version_id = 1,\n    .minimum_version_id = 1,","    .version_id = 2,\n    .minimum_version_id = 2,"),
])
edit("hw/ifx/usart/usart-kernel.h",[("    bool is_txd_selected;\n","")])
edit("hw/ifx16/port/port.c",[
    ("    qemu_irq first_functions[PIN_COUNT];\n",""),
    ("    qemu_set_irq(p->first_functions[pin], function == 1);\n",""),
    ('    qdev_init_gpio_out_named(DEVICE(obj), p->first_functions, "FUNCTION1", PIN_COUNT);\n',""),
])
p=root/"hw/ifx16/soc/chips.c"
s=p.read_text()
s,n=re.subn(r'^ *\{ "PORT",\s+"FUNCTION1",\s+116,\s+"ASC0",\s+"TXD_EN",\s+0 \},\n',"",s,flags=re.M)
if n!=1: raise RuntimeError("missing exact PMB7850 redundant TXD wire")
p.write_text(s)
