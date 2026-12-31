#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify reads of public PMB7850 SCU identification registers.
The native SoC callback returns its original values. No guest data,
register values, addresses, program counter, or firmware bytes are logged.
"""
import argparse
from pathlib import Path

def apply(root):
    p=root/"hw/ifx16/soc/soc.c"
    s=p.read_text()
    for include in ('#include "qemu/log.h"', '#include "qemu/timer.h"'):
        if include not in s:
            a='#include "qemu/osdep.h"'
            assert s.count(a)==1
            s=s.replace(a,a+'\n'+include,1)
    a='''static uint64_t constant_read(void *opaque, hwaddr _offset, unsigned _size) {
    const C166ChipConstant *constant = opaque;

    return constant->value;
}'''
    assert s.count(a)==1
    s=s.replace(a,'''static uint64_t constant_read(void *opaque, hwaddr _offset, unsigned _size) {
    const C166ChipConstant *constant = opaque;

    /* This observer is deliberately restricted to the public SCU
     * identification register names, and does not change their values. */
    if (g_strcmp0(g_getenv("EGOLD_C55_SCU_IDENT_OBSERVE"), "1") == 0) {
        static const char *const names[] = {
            "SCU.ID", "SCU.IDMEM2", "SCU.IDMEM", "SCU.IDCHIP",
            "SCU.IDMANUF", "SCU.EMU_ID",
        };
        static uint32_t counts[ARRAY_SIZE(names)];
        for (unsigned i = 0; i < ARRAY_SIZE(names); i++) {
            if (strcmp(constant->name, names[i]) == 0) {
                if (counts[i] < UINT32_MAX) ++counts[i];
                uint32_t n = counts[i];
                if ((n & (n - 1)) == 0) {
                    qemu_log_mask(LOG_GUEST_ERROR,
                        "egold-scu-ident ns=%" PRId64 " kind=%u count=%u\\n",
                        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), i, n);
                }
                break;
            }
        }
    }
    return constant->value;
}''',1)
    p.write_text(s)

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("qemu",type=Path);a=ap.parse_args();apply(a.qemu)
