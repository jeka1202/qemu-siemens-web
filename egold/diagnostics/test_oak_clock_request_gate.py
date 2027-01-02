#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify measured DSP clock request using original ROM and synthetic commands.
Physical wait semantics: egold-dev unit/dsp/dsp-hw.c.
No original handset image or invented command completion.
"""
from pathlib import Path
import argparse,json,os,re,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom,pwords,dwords,single_step=False):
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
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        categories=Path(d)/"categories.log"
        env=os.environ.copy();env.pop("EGOLD_OAK_SINGLE_STEP",None)
        env["EGOLD_DSP_MEASURED_CLOCK_GATE"]="1"
        cmd.extend(["-d","guest_errors","-D",str(categories)])
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def step(ns):return int(t(f"clock_step {ns}").split()[1],0)
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                out["chip_default_request"]=bool(rw(0xefd4)&4)
                ww(0xefd4,0)
                ww(0xef3c,0xffff);ww(0xe800,0);ww(0xe802,0)
                ww(0xefe0,1);step(10000)
                out["dsp_reset_preserves_gate_off"]=(rw(0xefd4)&4)==0
                out["status_off"]=(rw(0xefd8)&4)==0
                out["held_reset_no_execution"]=rw(0xe800)==0 and rw(0xe802)==0
                ww(0xefe0,0)
                out["release_not_instant"]=rw(0xe800)==0
                step(500000)
                out["clock_off_prevents_startup"]=rw(0xe800)==0 and rw(0xe802)==0
                ww(0xefd4,4)
                out["status_on"]=bool(rw(0xefd8)&4)
                step(500000)
                out["original_version_written"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                def submit(command,addr,count):
                    ww(0xe800,command);ww(0xe802,addr);ww(0xe804,count)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    pending=bool(rw(0xef3e)&1)
                    step(500000)
                    completed=not bool(rw(0xef3e)&1)
                    return pending,completed,[rw(0xe806+2*i) for i in range(count)]
                # Explicitly gated host command must not complete without core clock.
                ww(0xefd4,0)
                ww(0xe800,3);ww(0xe802,0x1000);ww(0xe804,3)
                ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                step(500000)
                out["gated_command_pending"]=bool(rw(0xef3e)&1)
                ww(0xefd4,4)
                ww(0xf1b2,1);ww(0xf1b2,0)
                step(500000)
                out["fresh_pulse_after_resume"]=not bool(rw(0xef3e)&1) and [rw(0xe806+2*i) for i in range(3)]==list(pwords[:3])
                pending,done,data=submit(3,0x1000,3)
                out["pread_pending_after_pulse"]=pending
                out["pread_original_rom"]=done and data==list(pwords[:3])
                pending,done,data=submit(4,0x4000,3)
                out["dread_pending_after_pulse"]=pending
                out["dread_original_rom"]=done and data==list(dwords[:3])
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if "harness_error" in out:
                log.seek(0);out["synthetic_host_log_tail"]=log.read()[-2000:].decode(errors="replace")
        marks=[]
        if categories.exists():
            for line in categories.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-dsp-clock-gate ns=-?\d+ event=([0-3]) measured=1 count=\d+",line)
                if m:marks.append(int(m[1]))
        out["clock_gate_categories"]={0,1,2,3}<=set(marks)
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Measured DSP clock request fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    p.add_argument("--single-step",action="store_true")
    a=p.parse_args()
    pw=check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    dw=check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data,pw,dw,a.single_step)
