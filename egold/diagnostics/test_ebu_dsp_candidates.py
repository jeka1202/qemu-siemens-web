#!/usr/bin/env python3
"""Synthetic EBU latch and mailbox transport test. No handset or identity data."""
import argparse,json,pathlib,subprocess,tempfile,time
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp

def run(binary,board,mode,command_kind):
    out={"mode":mode,"command_kind":command_kind,"synthetic":True,"checks":{}}
    ports=set()
    while len(ports)<3: ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off","-accel","tcg,tb-size=32"]
    if mode=="ebu":
        cmd+=["-global","c166-ebu.egold-bus-extension-candidate=on"]
    if mode=="dsp":
        cmd+=["-global","pmb7850-mailbox.egold-transport-busy-candidate=on"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(name,a,b):out["checks"][name]={"actual":a,"expected":b,"pass":a==b}
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                check("extension0 reset",rw(0xffd8),0)
                check("extension1 reset",rw(0xffda),0)
                # Isolated control latches must not alter BUSCON state.
                old0,old1=rw(0xff0c),rw(0xff14)
                ww(0xffd8,0x1357);ww(0xffda,0x2468)
                check("CS0 independent latch",rw(0xffd8),0x1357 if mode=="ebu" else 0)
                check("CS1 independent latch",rw(0xffda),0x2468 if mode=="ebu" else 0)
                check("BUSCON0 unchanged",rw(0xff0c),old0)
                check("BUSCON1 unchanged",rw(0xff14),old1)
                ww(0xffd8,0)
                check("CS0 restore clears only CS0",rw(0xffd8),0)
                check("CS1 retained",rw(0xffda),0x2468 if mode=="ebu" else 0)
                # Device address configuration from the existing synthetic mailbox fixture.
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                # Bounded deterministic core execution; a wall-time sleep
                # under icount may run through the handset watchdog deadline.
                start=0xf300;end=start+1024
                for pos in range(start,end+2,2):ww(pos,0x00cc)
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                reg(0x10,start,4)
                def pulse(command):
                    ww(0xe806,command);ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                def advance():
                    reg(0x10,start,4)
                    rsp(gs,"c")
                    assert int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")==end
                if command_kind=="known":
                    pulse(1)
                    check("known command busy",rw(0xef3e)&1,1)
                    advance()
                    check("known command completes same as baseline",rw(0xe806),0x8001)
                    check("known command idle",rw(0xef3e)&1,0)
                else:
                    pulse(0x1234)
                    check("unknown transport candidate busy only",rw(0xef3e)&1,1 if mode=="dsp" else 0)
                    check("unknown command unmodified while pending",rw(0xe806),0x1234)
                    advance()
                    check("unknown transport becomes idle",rw(0xef3e)&1,0)
                    check("unknown command never completed or modified",rw(0xe806),0x1234)
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["synthetic_log_tail"]=log.read()[-1000:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True);a=p.parse_args()
    results=[run(a.qemu,a.board,m,k) for m,k in (("off","known"),("dsp","known"),("off","unknown"),("ebu","unknown"),("dsp","unknown"))]
    s=json.dumps(results,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(r["pass"] for r in results),"candidate or baseline fixture failed"
