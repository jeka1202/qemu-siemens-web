#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in removal of the legacy E806 mailbox register overlay.

The native pinned C166 SoC already supplies the 1KiB XBUS shared RAM
window (E800..EBFF in its default mapping). Physical C60 egold-dev
unit/dsp/dsp-hw.h and dsp-hw.c identify E806 as transfer word 3, not
an independent peripheral register. In authentic ROM mode remove
only this redundant overlay and keep real CF/IRQ/register handling.
The existing XBUS RAM's whole-word and replicated-byte-write behavior
then applies uniformly. No original ROM values or commands changed.
"""
from pathlib import Path
import sys

p=Path(sys.argv[1])/"hw/ifx16/soc/soc.c"
s=p.read_text()
a="            uint32_t address = module->mmio[j].addr;"
b=a+"""
            if (address == 0xe806 && !strcmp(module->name, "MAILBOX") &&
                object_property_get_bool(OBJECT(dev), "egold-oak-mask-rom", &error_abort) &&
                !g_strcmp0(g_getenv("EGOLD_NATIVE_SHARED_RAM"), "1")) {
                /* This is an ordinary shared RAM word in the measured ROM mode.
                 * Keep the historical mailbox alias only in the control mode. */
                continue;
            }"""
assert s.count(a)==1
p.write_text(s.replace(a,b,1))
