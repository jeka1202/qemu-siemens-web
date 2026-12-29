#!/usr/bin/env python3
"""Physical C60 IRQ / PEC sampling during ATOMIC/EXTR sequences.
Reference: egold-dev/unit/cpu-atomic/test.c and sequences.S, pinned
36b50f198be6b5c96657ab8e8f015e04610c241f. Independent CPU code, no firmware.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import (QMP,connect_tcp,port,qtest,rsp,mov_imm,mov_out,
    bitop,add_imm,N,RETI,control,ic)

CASES={
    "unlocked":(N,1),
    "atomic1":((0x00d1,),1),
    "atomic2":((0x10d1,),2),
    "atomic3":((0x20d1,),3),
    "atomic4":((0x30d1,),4),
    "extr4":((0xb0d1,),4),
    "nested":((0x30d1,)+add_imm(4,1)*3+(0x30d1,),7),
    "reserved01":((0x70d1,),1),
    "reserved11":((0xf0d1,),1),
}
def run(binary,board,mode,kind):
    out={"mode":mode,"case":kind,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                gs.settimeout(4);q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def program(a,words):
                    for i,w in enumerate(words):ww(a+2*i,w)
                    assert all(rw(a+2*i)==w for i,w in enumerate(words))
                def check(label,a,b):out["checks"][label]={"actual":a,"expected":b,"pass":a==b}
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                ww(0xfd00,0xffff);ww(0xffa8,0)
                ww(ic(0),control(5 if mode=="irq" else 14))
                ww(0xfed0,0);ww(0xfce0,0xfa08);ww(0xfce2,0xfd00)
                ww(0xfec0,0xff if mode=="pec" else 0)
                program(4*16,(0x00fa,0xf500));program(0xf500,mov_out(4,0xfd00)+add_imm(6,1)+RETI)
                lock,expected=CASES[kind]
                main=mov_imm(4,0)+mov_imm(6,0)+bitop(0xff10,11,True)+N*12
                main+=bitop(ic(0),7,True)+N*2+lock+add_imm(4,1)*20+bitop(0xff10,11,False)+N*3
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                out["stop"]=rsp(gs,"c")[:32]
                check("main returns",get(0x10),end)
                check("physical sampled ADD count",rw(0xfd00),expected)
                check("all main increments retired",get(4),23 if kind=="nested" else 20)
                check("system stack restored",get(0x1a),0xfd60)
                check("request acknowledged",rw(ic(0))&0x80,0)
                check("ordinary interrupt handler count",get(6),1 if mode=="irq" else 0)
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["log_tail"]=log.read()[-600:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,m,k) for m in ("irq","pec") for k in CASES]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"Physical IRQ/PEC locked-sequence sampling differs"
