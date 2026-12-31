#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise original ROM resident dispatch, distinct from its bootstrap API.

Source: pinned public egold-dev 1203 listing, resident vector 1012,
dispatcher 180a..1828 and configuration handlers 1867/18cc. The fixture
uses only dummy values and actual native instructions in a synthetic
device. No handset image, raw return data, forced acknowledgement or
physical RF activity.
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
         "-global","pmb7850-mailbox.egold-oak-paced=on",
         "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
         "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve())]
    out={}
    env=os.environ.copy();env["EGOLD_NATIVE_SHARED_RAM"]="1"
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        trace=Path(d)/"private-synthetic-dsp.log"
        cmd+=["-d","guest_errors","-D",str(trace)]
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw {a:#x}").split()[1],16)
                def ww(a,v):t(f"writew {a:#x} {v:#x}")
                def step(ns):t(f"clock_step {ns}")
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                ww(0xef3c,0xffff);ww(0xe800,0);ww(0xe802,0)
                ww(0xefe0,1);step(10000);ww(0xefe0,0);step(500000)
                out["original_bootstrap_startup"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                # Enter the public immutable resident-program vector using
                # the actual bootstrap BRANCH operation; no altered ROM.
                ww(0xe800,2);ww(0xe802,0x1012)
                ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                step(10000000)
                out["bootstrap_branch_completed"]=not bool(rw(0xef3e)&1)
                synthetic_response_categories=[]
                def service(command,args):
                    ww(0xe806,command)
                    for i,value in enumerate(args):ww(0xe808+2*i,value)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    step(5000000)
                    done,value=not bool(rw(0xef3e)&1),rw(0xe806)
                    synthetic_response_categories.append({"completed":done,"unchanged_command":value==command,"zero":value==0,"negative":bool(value&0x8000)})
                    return done,value
                # Public resident configuration handler validates its first
                # operand, then packed timing fields and final internal value.
                args=[0x74,0x0303]+[0]*8+[1]
                done,value=service(1,[0x75]+args[1:])
                out["resident_config_rejects_invalid"]=done and value==0
                done,value=service(1,args)
                out["resident_config_accepts_valid"]=done and value==0xffff
                # Second public handler copies an ordinary parameter block to
                # internal data memory and rejects an unsupported selector.
                done,value=service(4,[5]+[0]*8)
                out["resident_block_rejects_invalid"]=done and value==0
                done,value=service(4,[0]+[0x20]*8)
                out["resident_block_accepts_valid"]=done and value==0xfffc
                q.call("quit")
        except Exception as e:out["harness_error"]=type(e).__name__
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if trace.exists():
                import re
                rows=trace.read_text(errors="replace").splitlines()
                snapshots=[]
                faults=[]
                for line in rows:
                    m=re.fullmatch(r"mask-rom-dsp: snapshot state=(\w+) calls=(\d+) instr=(\d+) pram=(\d+) pw=(\d+) sw=(\d+) pulses=(\d+) irq=(\d+) ns=-?\d+ enabled_groups=(\d+)",line)
                    if m:snapshots.append(m.groups())
                    m=re.fullmatch(r"Mask ROM DSP halted pc=[0-9a-f]+ result=(\d+) op=(\S+) form=(\S+) a0=(\S+) a1=(\S+) a2=(\S+)",line)
                    if m:faults.append(m.groups())
                print("Synthetic resident snapshots:",json.dumps(snapshots[-12:]))
                print("Synthetic resident faults:",json.dumps(faults[:4]))
                if "synthetic_response_categories" in locals():
                    print("Synthetic resident reply categories:",json.dumps(synthetic_response_categories))
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Resident DSP configuration fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data)
