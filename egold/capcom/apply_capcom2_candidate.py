#!/usr/bin/env python3
"""Experimental CAPCOM2 timing and CC22 storage.
PMB7850 hwdb identifies CAPCOM2 and its control register FF20/ID FFEE.
C167 family CAPCOM2 map places T7/T8 at F050/F052, their reloads at
F054/F056, and CC22 at FE6C. Original C55 repeatedly accesses F052/FE6C
before B102. The exact PMB7850 mapping and compare/IRQ routing remain
unmeasured. Reuse the timer implementation as a separate candidate device;
Mode0 IRQ route is an explicit derivative candidate: C167 CC22IC F16C
corresponds to physical register IC54 in PMB7850 hwdb. No guessed port
output wiring, no forced register values or firmware mutation.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/soc/chips.c"
s=p.read_text()
a="static const C166ChipModule pmb7850_modules[] = {"
if s.count(a)!=1:raise RuntimeError("PMB module anchor changed")
s=s.replace(a,"""static const C166ChipMmio pmb7850_capcom2_candidate_mmio[] = {
    { 0x0000, 0xFE6C }, /* candidate CC22 storage */
    { 0x0002, 0xF050 }, { 0x0004, 0xF052 },
    { 0x0006, 0xF054 }, { 0x0008, 0xF056 },
    { 0x000A, 0xFF20 }, { 0x000C, 0xFF22 }, { 0x000E, 0xFF24 },
};

"""+a+'\n    { "CAPCOM2", "pmb7850-capcom1", "FCPU", pmb7850_capcom2_candidate_mmio, ARRAY_SIZE(pmb7850_capcom2_candidate_mmio), NULL, 0 },')
a="static const C166ChipProperty pmb7850_properties[] = {"
if s.count(a)!=1:raise RuntimeError("PMB property anchor changed")
s=s.replace(a,a+'\n    { "CAPCOM2", "cc22-mode0", "on" },')
a="static const C166ChipWire pmb7850_wires[] = {"
if s.count(a)!=1:raise RuntimeError("PMB wire anchor changed")
s=s.replace(a,a+'\n    { "CAPCOM2", "compare", 0, "ITC", "irq", 54 },')
p.write_text(s)
