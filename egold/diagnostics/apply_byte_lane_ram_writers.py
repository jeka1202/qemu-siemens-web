#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in writer ancestry categories for RAM-backed values.

CPU/PEC identify tracked stores in the sidecar lineage, not an exclusive
last writer. DSP identifies a read from an existing precise DSP-write
marker. No addresses, payloads, branch outcomes or identities are emitted.
Uses origin bits 1,2,4 instead of NOR geometry; retains transport and
translated-constant categories. Guest execution and default mode unchanged.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
p="target/c166/op_helper.c"
a="static unsigned lane_origin_union(unsigned packed){"
edit(p,a,r'''static bool lane_writer_origin_enabled(void)
{
    return lane_const_origin_enabled() &&
        g_strcmp0(g_getenv("EGOLD_LANE_RAM_WRITERS"),"1")==0;
}
enum { LM_CPU_STORE=1, LM_PEC_STORE=2, LM_DSP_MARKED=4 };
'''+a)
edit(p,"                tag|=(mode==1?lane_public_nor_relation(mr,off):LM_UNCLASSIFIED)<<16;",
       "                if(!lane_writer_origin_enabled())tag|=(mode==1?lane_public_nor_relation(mr,off):LM_UNCLASSIFIED)<<16;")
edit(p,"            if (egold_dsp_startup_origin(mr,off) ||\n                egold_dsp_response_origin(mr,off)) tag=LANE_DSP;",
r'''            if (egold_dsp_startup_origin(mr,off) ||
                egold_dsp_response_origin(mr,off)) {
                tag=LANE_DSP;
                if(lane_writer_origin_enabled())tag|=LM_DSP_MARKED<<16;
            }''')
edit(p,"void HELPER(egold_lane_mem_write)(uint32_t addr,uint32_t width,uint32_t tag)",
     "static void lane_mem_write_class(uint32_t addr,uint32_t width,uint32_t tag,unsigned writer)")
edit(p,"            lane_put((uint8_t *)memory_region_get_ram_ptr(mr)+off,t);",
       "            if(lane_writer_origin_enabled())t|=(writer|LM_RAM_TRANSIT)<<16;\n            lane_put((uint8_t *)memory_region_get_ram_ptr(mr)+off,t);")
a="uint32_t HELPER(egold_lane_alu)(uint32_t a,uint32_t b,uint32_t mode)"
edit(p,a,r'''void HELPER(egold_lane_mem_write)(uint32_t addr,uint32_t width,uint32_t tag)
{
    lane_mem_write_class(addr,width,tag,LM_CPU_STORE);
}
'''+a)
a="uint32_t egold_lane_native_increment_tag(uint32_t tag)"
edit(p,a,r'''void egold_lane_native_pec_write_tag(uint32_t addr,uint32_t width,uint32_t tag)
{
    if(egold_lane_native_enabled())lane_mem_write_class(addr,width,tag,LM_PEC_STORE);
}
'''+a)
edit("target/c166/cpu.h","void egold_lane_native_write_tag(uint32_t addr,uint32_t width,uint32_t tag);",
     "void egold_lane_native_write_tag(uint32_t addr,uint32_t width,uint32_t tag);\nvoid egold_lane_native_pec_write_tag(uint32_t addr,uint32_t width,uint32_t tag);")
p2=root/"hw/ifx16/pec/transfer.c"
s=p2.read_text()
assert s.count("egold_lane_native_write_tag(")==5,s.count("egold_lane_native_write_tag(")
p2.write_text(s.replace("egold_lane_native_write_tag(","egold_lane_native_pec_write_tag("))
# Verification flag is enabled only by the independent synthetic PEC fixture.
edit(p,"    uint32_t got=egold_lane_native_read_tag(addr,width)&0xffff;",
r'''    uint32_t got_full=egold_lane_native_read_tag(addr,width);
    uint32_t got=got_full&0xffff;
    if(lane_writer_origin_enabled())qemu_log_mask(LOG_GUEST_ERROR,
        "egold-synthetic-pec-writer source=%u target=%u\n",
        lane_origin_union(tag)&7,lane_origin_union(got_full)&7);''')
