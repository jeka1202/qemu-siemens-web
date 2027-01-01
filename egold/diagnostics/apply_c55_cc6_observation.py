#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in, category-only CAPCOM1 CC6 / ITC22 observer.
No device behavior changes, raw register data, addresses or guest PC in logs.
See Panasonic EB-X400 schematic p81, T11 KP1/CC06IOB; exact C55 mux unconfirmed.
"""
from pathlib import Path
import sys

def apply(root):
    def edit(name,a,b):
        p=root/name
        s=p.read_text()
        assert s.count(a)==1,(name,a,s.count(a))
        p.write_text(s.replace(a,b,1))
    cap="hw/ifx/capcom/capcom-kernel.c"
    itc="hw/ifx16/itc/itc.c"
    # Existing stopped-compare patch already includes qemu/log.h.
    edit(cap,"uint32_t ifx_capcom_kernel_read(IfxCapcomKernel *p, uint32_t offset) {",r'''
static void egold_cc6_note(IfxCapcomKernel *p, unsigned category) {
    if (g_strcmp0(g_getenv("EGOLD_C55_CC6_OBSERVE"), "1") ||
        g_strcmp0(DEVICE(p)->id, "CAPCOM1")) return;
    static uint32_t counts[8];
    uint32_t *n = &counts[category];
    if (*n == UINT32_MAX) return;
    ++*n;
    if ((*n & (*n - 1)) == 0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-cc6-observe ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),category,*n);
}
uint32_t ifx_capcom_kernel_read(IfxCapcomKernel *p, uint32_t offset) {
    if (offset == CAPCOM_CC0 + 6 * 4) egold_cc6_note(p,0);
    if (offset == CAPCOM_CCM1) egold_cc6_note(p,1);
    if (offset == CAPCOM_PISEL) egold_cc6_note(p,2);''')
    edit(cap,"void ifx_capcom_kernel_write(IfxCapcomKernel *p, uint32_t offset, uint32_t value) {",r'''
void ifx_capcom_kernel_write(IfxCapcomKernel *p, uint32_t offset, uint32_t value) {
    if (offset == CAPCOM_CC0 + 6 * 4) egold_cc6_note(p,3);
    if (offset == CAPCOM_CCM1) {
        unsigned mode=(value >> 8)&7;
        egold_cc6_note(p,mode==0 ? 4 : mode<=3 ? 5 : 6);
    }
    if (offset == CAPCOM_PISEL) egold_cc6_note(p,7);''')
    edit(itc,'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"')
    edit(itc,"static void itc_acknowledge(C166IrqController *controller, const C166IrqRequest *request) {",r'''
static void egold_ic22_note(unsigned category) {
    if (g_strcmp0(g_getenv("EGOLD_C55_CC6_OBSERVE"), "1")) return;
    static uint32_t counts[6];
    uint32_t *n = &counts[category-8];
    if (*n == UINT32_MAX) return;
    ++*n;
    if ((*n & (*n - 1)) == 0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-cc6-observe ns=%" PRId64 " category=%u count=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),category,*n);
}
static void itc_acknowledge(C166IrqController *controller, const C166IrqRequest *request) {
    if (request->vector == 22) egold_ic22_note(12);''')
    edit(itc,"static bool itc_transfer(C166IrqController *controller, const C166IrqRequest *request) {",
        "static bool itc_transfer(C166IrqController *controller, const C166IrqRequest *request) {\n    if (request->vector == 22) egold_ic22_note(13);")
    edit(itc,"static void itc_set_request(void *opaque, int n, int level) {",
        "static void itc_set_request(void *opaque, int n, int level) {\n    if (n == 22 && level) egold_ic22_note(11);")
    edit(itc,"static uint32_t itc_read(Ifx16Module *module, uint32_t offset) {",
        "static uint32_t itc_read(Ifx16Module *module, uint32_t offset) {\n    if (offset == ITC_IC22) egold_ic22_note(8);")
    edit(itc,"static void itc_write(Ifx16Module *module, uint32_t offset, uint32_t value) {",
        "static void itc_write(Ifx16Module *module, uint32_t offset, uint32_t value) {\n    if (offset == ITC_IC22) egold_ic22_note(value & ITC_IC_IE ? 9 : 10);")

def fixture(binary,board):
    import os,subprocess,tempfile,re
    from test_itc_physical import QMP,connect_tcp,port,qtest
    def observe(other_module):
        ports=set()
        while len(ports)<2: ports.add(port())
        qp,tp=ports
        env=os.environ.copy()
        env["EGOLD_C55_CC6_OBSERVE"]="1"
        with tempfile.TemporaryDirectory() as d:
            logpath=Path(d)/"log"
            cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),"-accel","qtest",
                 "-display","none","-monitor","none","-serial","none","-nic","none",
                 "-d","guest_errors","-D",str(logpath),"-qtest-log","NUL",
                 "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
                 "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off"]
            with (Path(d)/"stderr").open("w+b") as err:
                proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=err,stderr=err,env=env)
                try:
                    with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                        q=QMP(qs);t=qtest(ts)
                        def read(a):return int(t(f"readw {a:#x}").split()[1],16)
                        def write(a,v):t(f"writew {a:#x} {v:#x}")
                        write(0xff54,0);write(0xff54,0x100);write(0xff54,0x500)
                        assert read(0xff54)&0x700==0x500
                        write(0xfe8c,0x1234);assert read(0xfe8c)==0x1234
                        write(0xff84,0);write(0xff84,0x40);assert read(0xff84)&0x40
                        if other_module:
                            # Repeat enough to cross a power-of-two marker even
                            # when the primary access includes internal RMW.
                            for _ in range(16):
                                write(0xff24,0x100);assert read(0xff24)&0x700==0x100
                                write(0xfe6c,0x5678);assert read(0xfe6c)==0x5678
                        q.call("quit")
                    proc.wait(5)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:proc.wait(3)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
            counts={}
            for line in logpath.read_text(encoding="utf-8",errors="replace").splitlines():
                m=re.fullmatch(r"egold-cc6-observe ns=-?\d+ category=(\d+) count=(\d+)",line)
                if m:
                    cat,count=map(int,m.groups());counts[cat]=max(counts.get(cat,0),count)
        return counts
    primary=observe(False)
    mixed=observe(True)
    # These are synthetic QTest-generated categories, not handset data.
    print("Synthetic CC6 primary categories:",primary)
    print("Synthetic CC6 mixed categories:",mixed)
    assert all(primary.get(k,0)>=1 for k in (0,1,3,4,5,6,8,9,10))
    assert mixed==primary,"Other CAPCOM module changed CAPCOM1/IC22 category counts"
    print("Synthetic CC6/IC22 category observer checks passed")

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="--test":fixture(Path(sys.argv[2]),Path(sys.argv[3]))
    elif len(sys.argv)==2:apply(Path(sys.argv[1]))
    else:raise SystemExit("usage: apply_c55_cc6_observation.py QEMU_SRC | --test QEMU BOARD")
