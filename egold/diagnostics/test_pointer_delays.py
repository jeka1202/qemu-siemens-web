#!/usr/bin/env python3
"""Physical C60 CP/DPP2 pointer-use timing from egold-dev/unit/cpu-memory.
Independent data, execute complete sequences normally (no single-step).
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,mov_in,mov_out,N

def run(binary,board,kind,gap):
    out={"pointer":kind,"gap":gap,"checks":{}}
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
                ww(0xfd00,0xbeef)
                if kind=="cp":
                    ww(0xfa02,0x1111);ww(0xfb02,0x2222)
                    assert rw(0xfa02)==0x1111 and rw(0xfb02)==0x2222
                    main=(0x08e6,0xfb00)+N*gap+mov_out(1,0xfd00)+N*3
                    expect=0x1111 if gap<2 else 0x2222
                elif kind=="dpp2":
                    ww(0x60000,0x1111);ww(0x70000,0x2222)
                    assert rw(0x60000)==0x1111 and rw(0x70000)==0x2222
                    reg(0x14,0x18)
                    main=(0x02e6,0x1c)+N*gap+mov_in(4,0x8000)+N*2+mov_out(4,0xfd00)+N*2
                    expect=0x1111 if gap<1 else 0x2222
                else:raise ValueError(kind)
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK";out["stop"]=rsp(gs,"c")[:32]
                check("main completes",get(0x10),end)
                check("physical pointer sample",rw(0xfd00),expect)
                check("new pointer committed",get(0x19 if kind=="cp" else 0x14),0xfb00 if kind=="cp" else 0x1c)
                check("stack intact",get(0x1a),0xfd60)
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
    result=[run(a.qemu,a.board,k,g) for k,n in (("cp",3),("dpp2",2)) for g in range(n)]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"Physical CP/DPP pointer timing differs"
