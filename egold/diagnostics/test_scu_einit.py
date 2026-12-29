#!/usr/bin/env python3
"""Physical-reference SCU protection at EINIT.
egold-dev unit/einit/test.c pinned36b50f198be6b5c96657ab8e8f015e04610c241f:
before EINIT SCU unprotected, after EINIT write-protected, XBUS windows
remain writable. Synthetic core code only. No device identity, passwords,
protection bypass or flash programming.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,N

def run(binary,board):
    out={"synthetic":True,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(name,actual,expected):out["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                check("physical before EINIT unprotected",rw(0xf0c2)&0x1800,0)
                ww(0xf1dc,0x100)
                check("SCU control writable before EINIT",rw(0xf1dc)&0x700,0x100)
                # EINIT standard documented instruction, followed by NOP.
                start=0xf300
                ww(start,0x4ab5);ww(start+2,0xb5b5);ww(start+4,N[0])
                reg(0x10,start,4)
                assert rsp(gs,f"Z0,{start+4:x},2")=="OK"
                rsp(gs,"c")
                check("EINIT instruction completed",get(0x10),start+4)
                check("physical after EINIT write protected",rw(0xf0c2)&0x1800,0x1800)
                ww(0xf1dc,0x200)
                check("protected control ignores ordinary write",rw(0xf1dc)&0x700,0x100)
                ww(0xf01a,0x0e82)
                check("physical XBUS window stays writable",rw(0xf01a),0x0e82)
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["log_tail"]=log.read()[-500:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(x["pass"] for x in out["checks"].values()) and "harness_error" not in out
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=run(a.qemu,a.board);s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert result["pass"],"SCU EINIT protection differs from physical test"
