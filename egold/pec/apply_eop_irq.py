#!/usr/bin/env python3
"""Correct PEC EOP IRQ flag semantics, verified by physical C60 PEC tests.
Enabling a subnode after its end flag was latched does not replay the old
event; a newly raised flag while its enable is set still pulses EOPIC.
"""
import argparse
from pathlib import Path
def apply(root):
    path=root/"hw/ifx16/pec/pec-v2.c"
    s=path.read_text()
    before="""    uint16_t old_requests = (old >> 1) & old & PEC_SUBNODE_ENABLES;
    uint16_t requests = (value >> 1) & value & PEC_SUBNODE_ENABLES;

    p->subnodes[index] = value;
    if (requests & ~old_requests)
        qemu_irq_pulse(p->irq);"""
    after="""    /* A rising request flag, not an enable transition, generates EOPIC.
     * A completed block remains latched even while the subnode is disabled.
     * Enabling that old flag does not replay the completion interrupt. */
    uint16_t new_flags = ((value & ~old) >> 1) & PEC_SUBNODE_ENABLES;

    p->subnodes[index] = value;
    if (new_flags & value)
        qemu_irq_pulse(p->irq);"""
    if s.count(before)!=1:raise RuntimeError("Pinned PEC source anchor missing")
    path.write_text(s.replace(before,after,1))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
