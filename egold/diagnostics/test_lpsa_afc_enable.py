#!/usr/bin/env python3
"""Synthetic public LPSA/AFC output enable classification with no output changes.
Independent data, execute complete sequences normally (no single-step).
"""
import argparse,json,pathlib,subprocess,tempfile,os,re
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
        debug=pathlib.Path(d)/"gap.log"
        env=os.environ.copy();env["EGOLD_LPSA_STORAGE"]="0";env["EGOLD_AFC_LATCH"]="0";env["EGOLD_LPSA_AFC_ENABLE_OBSERVE"]="1"
        p=subprocess.Popen(cmd+["-d","guest_errors","-D",str(debug)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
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
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                ww(0xf01a,0x0ec1);ww(0xf11a,0x14bf)
                check("LPSA ID mapped",rw(0xed08),0xa100)
                check("AFC ID mapped",rw(0xef08),0xa701)
                def store(v,addr):return (0xf4e6,v)+mov_out(4,addr)
                main=N*2+store(0,0xed10)+(0xf4e6,0x5a5a)
                for i in range(64):main+=mov_out(4,0xed80+2*i)
                main+=store(0,0xed12)+store(0x11,0xed10)
                main+=store(0,0xef0a)+store(0x20,0xefd0)+store(0x8001,0xef0a)+store(0,0xefd0)+N*3
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK";out["stop"]=rsp(gs,"c")[:32]
                check("main completes",get(0x10),end)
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
            rows=re.findall(r"egold-lpsa-afc-enable ns=-?\d+ category=([0-9]|1[0-5]) count=(\d+)",debug.read_text(errors="replace") if debug.exists() else "")
            expected=[(cat,1) for cat in range(15) if cat!=7]
            out["checks"]["exact_output_enable_categories"]={"pass":sorted(tuple(map(int,r)) for r in rows)==expected}
            out["synthetic_categories"]=rows
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,"lpsa_afc_enable_categories",0)]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"LPSA/AFC enable observer fixture differs"
