#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare live and frame-latched TPU group enable mask.

The 16-bit hwdb documents GAB and TGERB/TGERT; related TPU latches
its enable mask at the frame boundary. Physical C60 notes one-event
prefetch, not exact group-latch semantics. This is an opt-in hypothesis
only where observed live/latch eligibility actually diverges.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/tpu/pmb7850_tpu.c";s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit("    uint64_t group_counts[8];","    uint64_t group_counts[12];\n    uint32_t group_frame_mask;")
edit(r'''        bool enabled=(groups&(UINT32_C(1)<<group))!=0;
        tpu_group_observe(s,enabled?0:1);''',r'''        bool live=(groups&(UINT32_C(1)<<group))!=0;
        bool latched=(s->group_frame_mask&(UINT32_C(1)<<group))!=0;
        if(live!=latched)tpu_group_observe(s,live?8:9);
        bool enabled=g_strcmp0(g_getenv("EGOLD_TPU_GROUP_FRAME_LATCH"),"1")==0?latched:live;
        tpu_group_observe(s,enabled?0:1);''')
edit("static void event_begin_frame(Pmb7850Tpu *s){\n    s->event_cursor=s->event_base;","static void event_begin_frame(Pmb7850Tpu *s){\n    s->group_frame_mask=((uint32_t)s->tgert<<16)|s->tpara;\n    s->event_cursor=s->event_base;")
edit("    case TPU_TGERT:s->tgert=value;break;\n    case TPU_TPARA:\n        s->tpara=value;","    case TPU_TGERT:\n        if(running(s)&&s->tgert!=(uint16_t)value)tpu_group_observe(s,11);\n        s->tgert=value;break;\n    case TPU_TPARA:\n        if(running(s)&&s->tpara!=(uint16_t)value)tpu_group_observe(s,10);\n        s->tpara=value;")
edit("    memset(s->group_counts,0,sizeof(s->group_counts));","    memset(s->group_counts,0,sizeof(s->group_counts));s->group_frame_mask=0;")
p.write_text(s)
