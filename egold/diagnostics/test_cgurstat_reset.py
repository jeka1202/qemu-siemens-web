#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify candidate RTCRST control reset and preservation of backed RTC count."""
from pathlib import Path
import argparse,json,os,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom,enabled):
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-accel","qtest","-display","none","-monitor","none","-serial","none","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
         "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
         "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
         "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve())]
    out={}
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        env=os.environ.copy();env["EGOLD_CGURST_RTC_RESET"]=str(int(enabled));env["EGOLD_CGURST_OBSERVE"]="1"
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def advance(ns):
                    word=t(f"clock_step {ns}").split()
                    if len(word)!=2:raise RuntimeError("clock_step unavailable")
                    return int(word[1],0)
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                ww(0xefe0,1);ww(0xefe0,0)
                out["original_rom_startup"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                # Public RTC register addresses, no fixture firmware.
                ww(0xf0c8,0x10)
                ww(0xf0d4,0x3456)
                out["initial_rtc_access"]=bool(rw(0xf1cc)&0x8000)
                out["initial_backed_count"]=rw(0xf0d4)==0x3456
                ww(0xefe0,4)
                out["rtcrst_readback"]=bool(rw(0xefe0)&4)==enabled
                out["rtc_control_reset"]=rw(0xf0c8)==(0 if enabled else 0x10)
                out["rtc_backed_count_preserved"]=rw(0xf0d4)==0x3456
                ww(0xf0c8,0x10)
                out["held_write_rejected"]=rw(0xf0c8)==(0 if enabled else 0x10)
                ww(0xefe0,0)
                ww(0xf0c8,0x10)
                out["release_restores_access"]=bool(rw(0xf1cc)&0x8000)
                out["release_keeps_backed_count"]=rw(0xf0d4)==0x3456
                # SIMRST is observed only; do not synthesize a card or readback.
                ww(0xefe0,2)
                out["sim_not_fabricated"]=not bool(rw(0xefe0)&2)
                ww(0xefe0,0)
                q.call("quit")
        except Exception as e:
            out["harness_error"]=repr(e)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if "harness_error" in out:
                log.seek(0);out["synthetic_host_log_tail"]=log.read()[-2000:].decode(errors="replace")
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"RTCRST control reset fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    for state in (False,True):run(a.qemu,a.board,a.program,a.data,state)
