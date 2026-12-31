#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Count completed native PEC moves by coarse source/target bus category.
The measured C166S external RAM transfer cost differs from the generic
QEMU two-cycle PEC charge. No guest values, addresses or timing changes.
"""
import argparse
from pathlib import Path

def apply(root):
    p=root/"hw/ifx16/pec/transfer.c";s=p.read_text()
    def once(old,new):
        nonlocal s
        assert s.count(old)==1,(old,s.count(old))
        s=s.replace(old,new,1)
    once('#include "transfer.h"', '#include "transfer.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"\n#include "qemu/rcu.h"')
    a="bool pec_execute_move(const C166CPU *cpu, const PecMove *move, bool *is_misaligned) {"
    once(a, r'''static unsigned pec_bus_kind(const C166CPU *cpu, uint32_t addr, bool write) {
    if(c166_cpu_is_internal(cpu, addr))return 0;
    if(c166_cpu_is_xbus_ram(cpu, addr))return 1;
    RCU_READ_LOCK_GUARD();
    hwaddr off=0,len=1;
    MemoryRegion *mr=address_space_translate(&address_space_memory,addr,&off,&len,write,MEMTXATTRS_UNSPECIFIED);
    return mr&&memory_region_is_ram(mr)&&!memory_region_is_romd(mr)?2:3;
}
static void pec_bus_observe(unsigned group) {
    static uint32_t counts[8];
    if(counts[group]<UINT32_MAX)++counts[group];
    uint32_t n=counts[group];
    if(n&&(n&(n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pec-bus ns=%" PRId64 " group=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,n);
}
'''+a)
    once("    if (move->increments_source)",'''    if(g_strcmp0(g_getenv("EGOLD_PEC_BUS_OBSERVE"),"1")==0){
        pec_bus_observe(pec_bus_kind(cpu, source_addr, false));
        pec_bus_observe(4+pec_bus_kind(cpu, target_addr, true));
    }
    if (move->increments_source)''')
    p.write_text(s)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
