#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Isolated execution of public resident dispatcher from authentic 1203 ROM.

The full resident boot requires an application interrupt-vector setup that
a blank synthetic board lacks. This separate synthetic unit fixture uses
the documented real PLOAD/BRANCH bootstrap to install a tiny independent
test caller in volatile DSP program RAM. It calls the unmodified public
ROM service routine, marks only test completion, and stops. No handset
firmware, invented reply, patched ROM or production bypass.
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
    env=os.environ.copy();env["EGOLD_NATIVE_SHARED_RAM"]="1";env["EGOLD_DSP_SERVICE_CLASS"]="1"
    out={}
    # CALL actual public dispatcher; then test-only completion marker and
    # hardware idle. The caller does not inspect or modify the ROM result.
    stub=[0x41c0,0x180a,0x5e1a,0x5aa5,0xd4bc,0xe1ff,0x2101,0xd4bc,0xe5a0,0x0000]
    with tempfile.TemporaryDirectory() as d,(Path(d)/"out").open("w+b") as log:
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
                def pulse():
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                def service(name,command,args,expected):
                    ww(0xef3c,0xffff);ww(0xf1b2,0)
                    ww(0xe800,0);ww(0xe802,0);ww(0xebfe,0)
                    ww(0xefe0,1);step(10000);ww(0xefe0,0);step(500000)
                    out[name+"_bootstrap"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                    # The boot PLOAD writes only our independent volatile caller.
                    ww(0xe800,0);ww(0xe802,0x0100);ww(0xe804,len(stub))
                    for i,w in enumerate(stub):ww(0xe806+2*i,w)
                    pulse();step(500000)
                    out[name+"_pload"]=not bool(rw(0xef3e)&1)
                    ww(0xebfe,0)
                    ww(0xe806,command)
                    for i,w in enumerate(args):ww(0xe808+2*i,w)
                    ww(0xe800,2);ww(0xe802,0x0100)
                    pulse();step(5000000)
                    out[name+"_caller_completed"]=rw(0xebfe)==0x5aa5
                    out[name+"_rom_result"]=not bool(rw(0xef3e)&1) and rw(0xe806)==expected
                args=[0x74,0x0303]+[0]*8+[1]
                service("config_invalid",1,[0x75]+args[1:],0)
                service("config_valid",1,args,0xffff)
                service("block_invalid",4,[5]+[0]*8,0)
                service("block_valid",4,[0]+[0x20]*8,0xfffc)
                service("unavailable_stub",5,[],0)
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
                faults=[];classes={}
                for line in rows:
                    m=re.fullmatch(r"Mask ROM DSP halted pc=[0-9a-f]+ result=(\d+) op=(\S+) form=(\S+) a0=(\S+) a1=(\S+) a2=(\S+)",line)
                    if m:faults.append(m.groups())
                    m=re.fullmatch(r"egold-dsp-public-service ns=-?\d+ category=([0-7]) count=(\d+)",line)
                    if m:
                        n,c=map(int,m.groups());classes[n]=max(c,classes.get(n,0))
                print("Synthetic public service classes:",json.dumps(classes))
                out["known_public_service_classification"]=classes.get(1,0)>=2 and classes.get(3,0)>=2 and classes.get(4,0)>=1 and not classes.get(0,0)
                print("Synthetic dispatcher faults:",json.dumps(faults[:4]))
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Resident DSP isolated fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data)
