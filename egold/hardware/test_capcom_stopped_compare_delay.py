#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Physical public CAPCOM stopped timer compare test with deterministic time."""
from pathlib import Path
import argparse,os,sys,subprocess,tempfile,json
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"diagnostics"))
from test_itc_physical import QMP,connect_tcp,port,qtest

def run(binary,board):
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),"-accel","qtest",
         "-display","none","-monitor","none","-serial","none","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off"]
    env=os.environ.copy();env["EGOLD_CAPCOM_STOPPED_DELAY"]="1";env["EGOLD_CAPCOM_STOPPED_OBSERVE"]="1"
    out={}
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw {a:#x}").split()[1],16)
                def ww(a,v):t(f"writew {a:#x} {v:#x}")
                def step(ns):t(f"clock_step {ns}")
                for i,(timer,cc,mode,outreg,ctl,irq) in enumerate((
                        (0xfe50,0xfe80,0xff52,0xff5c,0xff50,0xff78),
                        (0xf050,0xfe60,0xff22,0xff2c,0xff20,0xf160))):
                    ww(ctl,0);ww(mode,0);ww(outreg,0);ww(irq,0)
                    ww(cc,0x100);ww(mode,5)
                    for j in range(2):
                        ww(irq,0);ww(timer,0x100)
                        out[f"unit{i+1}_write{j+1}_not_instant"]=not bool(rw(irq)&0x80)
                        step(5000)
                        out[f"unit{i+1}_write{j+1}_delayed_event"]=bool(rw(irq)&0x80) and (rw(outreg)&1)==(1-j)
                    ww(timer,0x200);step(5000);ww(irq,0)
                    ww(cc,0x200);step(5000)
                    out[f"unit{i+1}_compare_write_no_event"]=not bool(rw(irq)&0x80)
                    ww(mode,0);ww(mode,5);step(5000)
                    out[f"unit{i+1}_mode_write_no_event"]=not bool(rw(irq)&0x80)
                    ww(mode,0)
                q.call("quit")
        except Exception as e:out["harness_error"]=type(e).__name__
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"CAPCOM stopped compare timing fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);p.add_argument("board",type=Path)
    a=p.parse_args();run(a.qemu,a.board)
