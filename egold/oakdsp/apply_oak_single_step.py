#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in one-instruction DSP scheduling quantum.

The active paced bridge otherwise executes eight instructions at the same
virtual timestamp before charging their cycles. A single instruction is
the smallest existing scheduling boundary; it is not a cycle-exact claim.
No clock rates, ROM contents or guest state are substituted.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
base="hw/ifx16/mailbox/"
edit(base+"pmb7850_oak_bridge.h",
     "    bool paced, pace_dispatch;",
     "    bool paced, pace_dispatch;\n    bool pace_single_step, pace_single_step_reported;")
edit(base+"pmb7850_oak_bridge.c",
     "s->pace_not_before_ns=s->last_module_ns;s->pace_dispatch=false;",
     """s->pace_not_before_ns=s->last_module_ns;s->pace_dispatch=false;
        s->pace_single_step=g_strcmp0(g_getenv("EGOLD_OAK_SINGLE_STEP"),"1")==0;
        s->pace_single_step_reported=false;""")
edit(base+"pmb7850_oak_bridge.c",
     "        uint32_t limit=s->paced?MIN(s->step_limit,8):s->step_limit;",
     """        uint32_t limit=s->paced?MIN(s->step_limit,s->pace_single_step?1:8):s->step_limit;
        if(s->paced&&s->pace_single_step&&!s->pace_single_step_reported){
            s->pace_single_step_reported=true;
            qemu_log_mask(LOG_GUEST_ERROR,"egold-oak-quantum ns=%" PRId64 " limit=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),limit);
        }""")
