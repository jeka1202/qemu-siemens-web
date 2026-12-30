#!/usr/bin/env python3
"""Experimental byte-write semantics for the command word in XBUS RAM.
Pinned upstream PMB7850 has 0x400 bytes of word-wide XBUS RAM at E800.
soc.c:xbus_ram_write replicates byte stores onto both halves of the word.
The existing E806 mailbox overlay instead uses generic partial-register writes.
Optional candidate makes E806 alone follow the surrounding RAM semantics.
No new DSP command, payload, identity, completion, or firmware edit.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path, replacements):
    p=root/path
    s=p.read_text()
    for a,b in replacements:
        assert s.count(a)==1,(path,a)
        s=s.replace(a,b,1)
    p.write_text(s)
edit("include/hw/ifx16/mod.h",[
    ("    void (*write)(Ifx16Module *module, uint32_t offset, uint32_t value);",
     """    void (*write)(Ifx16Module *module, uint32_t offset, uint32_t value);
    /* Optional device-specific byte bus semantics. Return false for normal register stores. */
    bool (*write_byte)(Ifx16Module *module, uint32_t offset, unsigned lane, uint8_t value);""")
])
edit("hw/ifx16/mod.c",[
    ("    if (size == 1) {\n        uint32_t other_byte",
     """    if (size == 1 && mc->write_byte &&
        mc->write_byte(mapping->module, offset, addr & 1, value)) {
        return;
    }
    if (size == 1) {
        uint32_t other_byte""")
])
edit("hw/ifx16/mailbox/pmb7850_mailbox.c",[
    ("    bool transport_busy_candidate;",
     "    bool transport_busy_candidate;\n    bool shared_command_byte_candidate;"),
    ("static void mbox_reset(Object *obj,ResetType type) {",
     """static bool mbox_write_byte(Ifx16Module *module, uint32_t offset,
                            unsigned lane, uint8_t value) {
    Pmb7850Mailbox *s=PMB7850_MAILBOX(module);
    if (offset != MBOX_COMMAND) {
        return false;
    }
    /* No raw command byte or data is recorded. */
    mbox_obs(s, "command-byte-write", MBOX_COMMAND);
    if (!s->shared_command_byte_candidate) {
        return false;
    }
    mbox_write(module, offset, value | ((uint16_t)value << 8));
    return true;
}
static void mbox_reset(Object *obj,ResetType type) {"""),
    ('    DEFINE_PROP_BOOL("egold-transport-busy-candidate", Pmb7850Mailbox, transport_busy_candidate, false),',
     """    DEFINE_PROP_BOOL("egold-transport-busy-candidate", Pmb7850Mailbox, transport_busy_candidate, false),
    DEFINE_PROP_BOOL("egold-shared-command-byte-candidate", Pmb7850Mailbox, shared_command_byte_candidate, false),"""),
    ('    mc->regs=&mbox_regs;mc->read=mbox_read;mc->write=mbox_write;',
     '    mc->regs=&mbox_regs;mc->read=mbox_read;mc->write=mbox_write;mc->write_byte=mbox_write_byte;')
])
