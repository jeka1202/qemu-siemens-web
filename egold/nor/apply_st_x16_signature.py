#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Experimental x16 electronic-signature command decode for ST 0020/0017.

M58LW064A table 1 assigns command inputs to DQ0..7. M58LW064D table 4
specifies 90h, but does not explicitly specify the upper input byte.
Keep this an independent opt-in for the shared signature. Use the existing
device responder unchanged. Never reinterpret a data, count or busy cycle.
"""
from pathlib import Path
import sys


def apply(root):
    path = root / "hw/block/cfi-flash/intel.c"
    source = path.read_text()
    anchor = "        if (!cfi_intel_command_is_declared(p->flash, value)) {"
    if source.count(anchor) != 1 or "EGOLD_ST_X16_SIGNATURE" in source:
        raise RuntimeError("unexpected Intel-compatible decoder")
    source = source.replace(anchor, """
        /* First idle x16 cycle, after busy handling and raw observations. */
        if (p->flash->vid == CFI_VENDOR_ST && p->flash->pid[0] == 0x0017 &&
            p->flash->algorithm == P_ID_INTEL_EXT && size == 2 &&
            (value & 0xff00) &&
            (value & 0xff) == CFI_INTEL_CMD_READ_DEVICE_IDENTIFIER &&
            g_strcmp0(g_getenv("EGOLD_ST_X16_SIGNATURE"), "1") == 0) {
            value &= 0xff;
        }
""" + anchor, 1)
    path.write_text(source)


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
