#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Physical AFE clock gate timing on synthetic PMB7850 + original Mask ROM.
Source: egold-dev unit/dsp/voice.c, 13056 oscillator clocks per sample.
Only one flag and deterministic clock intervals; no handset image, audio or data.
"""
from pathlib import Path
import argparse,json,os,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom):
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
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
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
                def submit(command,addr,value=None):
                    ww(0xe800,command);ww(0xe802,addr);ww(0xe804,1)
                    if value is not None:ww(0xe806,value)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    if rw(0xef3e)&1:raise RuntimeError("ROM operation did not complete")
                    return rw(0xe806)
                def flag():return bool(submit(4,0xe505)&2)
                ww(0xefd4,0)
                submit(1,0xe572,0)
                submit(1,0xe506,0)
                submit(1,0xe507,2)
                out["clock_off_initial"]=not flag()
                # Do not issue intervening DSP calls: elapsed time must
                # remain charged to the preceding disabled clock state.
                before=advance(2000000)
                ww(0xefd4,1)
                out["no_retroactive_sample_on_enable"]=not flag()
                early=advance(200000)
                out["no_sample_before_one_period"]=not flag()
                late=advance(500000)
                out["sample_after_one_period"]=flag()
                out["virtual_time_advanced"]=early-before==200000 and late-early==500000
                submit(1,0xe507,2);ww(0xefd4,0)
                advance(2000000)
                out["no_sample_while_disabled"]=not flag()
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
    assert out and all(v is True for v in out.values()),"Physical AFE clock gate fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data)
