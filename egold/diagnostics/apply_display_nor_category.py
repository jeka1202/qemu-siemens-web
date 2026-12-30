#!/usr/bin/env python3
"""Emit only fixed ordinary NOR lifecycle categories to LCD-only trace.
No addresses, data, flash identity/protection contents or register values.
Opt-in and no change to programming/timing behavior.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/intel.c"
    s=p.read_text()
    if '#include "qemu/log.h"' not in s:
        a='#include "qemu/osdep.h"'
        if s.count(a)!=1:raise RuntimeError("include anchor")
        s=s.replace(a,a+'\n#include "qemu/log.h"')
    # Existing 0.121 *fixed ordinary lifecycle* event anchors only.
    for category,expression in (
        ("setup","0"),
        ("submit","(unsigned)(error != 0)"),
        ("complete","(unsigned)is_failed"),
    ):
        # Match the already inserted fixed DEBUG_LOG block. Keep old
        # channel behavior intact; add a separate metadata-only event.
        import re
        expr=r'(DEBUG_LOG\(&p->flash->dbg,\s*"egold-nor-program ns=%" PRId64 " event='+category+r' failed=(?:0|%u)\\n",\s*qemu_clock_get_ns\(QEMU_CLOCK_VIRTUAL\)(?:,\s*[^;]+?)?\);)'
        def add(m):
            return m[0]+'''
    if (g_strcmp0(g_getenv("EGOLD_DISPLAY_NOR_CATEGORIES"), "1") == 0) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-display-nor ns=%" PRId64 " event='''+category+''' failed=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)('''+expression+'''));
    }'''
        s,n=re.subn(expr,add,s)
        if n!=1:raise RuntimeError("ordinary lifecycle anchor missing")
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
