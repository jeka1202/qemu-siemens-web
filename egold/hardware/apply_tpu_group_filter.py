#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional documented 16-bit TPU group filtering.

hwdb ip/ifx/16/TPU.cfg (includes PMB7850 ID AF01) specifies GAB bits
13:9 in event word0. Physical C60 tpu-events.c sets TGERB bit0
for group-zero entries. Related TPU implementation filters at fetch.
Actual C55 group semantics remain a testable hardware hypothesis.
No timer rate or trigger payload/response is changed.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/tpu/pmb7850_tpu.c";s=p.read_text()
def edit(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
edit("    bool event_valid,advancing;","    bool event_valid,advancing,event_group_enabled;\n    uint64_t group_counts[8];")
edit(r'''static void prefetch(Pmb7850Tpu *s){
    unsigned i=s->event_cursor;
    s->event_valid=s->measured&&i+2u<s->event_top&&i+2u<512;
    if(s->event_valid){s->event_first_word=s->ram[i];s->event_time_raw=s->ram[i+1];s->event_time=s->event_time_raw&0x7fff;s->event_trigger=s->ram[i+2];s->event_cursor=i+3;}
}''',r'''static void tpu_group_observe(Pmb7850Tpu *s,unsigned cat){
    if(g_strcmp0(g_getenv("EGOLD_TPU_GROUP_OBSERVE"),"1")!=0&&
       g_strcmp0(g_getenv("EGOLD_TPU_GROUP_FILTER"),"1")!=0)return;
    uint64_t n=++s->group_counts[cat];
    if(n<=4||(n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-tpu-group ns=%" PRId64 " category=%u count=%" PRIu64 " filtered=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n,
        (unsigned)(g_strcmp0(g_getenv("EGOLD_TPU_GROUP_FILTER"),"1")==0));
}
static void prefetch(Pmb7850Tpu *s){
    s->event_valid=false;
    if(!s->measured)return;
    bool filter=g_strcmp0(g_getenv("EGOLD_TPU_GROUP_FILTER"),"1")==0;
    for(unsigned n=0;n<171;n++){
        unsigned i=s->event_cursor;
        if(i+2u>=s->event_top||i+2u>=512)break;
        uint16_t first=s->ram[i];
        s->event_cursor=i+3;
        unsigned group=(first>>9)&31;
        uint32_t groups=((uint32_t)s->tgert<<16)|s->tpara;
        bool enabled=(groups&(UINT32_C(1)<<group))!=0;
        tpu_group_observe(s,enabled?0:1);
        tpu_group_observe(s,4+(first>>14)); /* entry type presence only */
        if(filter&&!enabled){tpu_group_observe(s,2);continue;}
        s->event_group_enabled=enabled;
        s->event_first_word=first;
        s->event_time_raw=s->ram[i+1];
        s->event_time=s->event_time_raw&0x7fff;
        s->event_trigger=s->ram[i+2];
        s->event_valid=true;
        break;
    }
}''')
edit("        uint16_t first=s->event_first_word,raw_time=s->event_time_raw;\n        prefetch(s);\n        if(time==s->count){","        uint16_t first=s->event_first_word,raw_time=s->event_time_raw;\n        bool group_enabled=s->event_group_enabled;\n        prefetch(s);\n        if(time==s->count){\n            if(!group_enabled)tpu_group_observe(s,3);")
edit("    s->event_valid=s->advancing=false;s->event_cursor=0;s->events=0;","    s->event_valid=s->advancing=s->event_group_enabled=false;s->event_cursor=0;s->events=0;\n    memset(s->group_counts,0,sizeof(s->group_counts));")
p.write_text(s)
