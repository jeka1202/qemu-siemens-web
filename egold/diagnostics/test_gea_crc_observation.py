#!/usr/bin/env python3
"""Synthetic documented CRC interface access category fixture.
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
        env=os.environ.copy();env["EGOLD_GEA_CRC_OBSERVE"]="1"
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
                check("GEA ID mapped",rw(0xec48),0xa401)
                def store(v,addr):return (0xf4e6,v)+mov_out(4,addr)
                main=N*2+store(0x000b,0xec50)+mov_in(5,0xec50)
                main+=store(0x1234,0xec52)+mov_in(5,0xec54)+mov_in(5,0xec56)+mov_in(5,0xec58)
                main+=store(0x04c1,0xec5e)+store(0x1db7,0xec60)+N*3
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
            rows=re.findall(r"egold-gea-crc ns=-?\d+ category=([0-9]|1[0-6]) count=(\d+)",debug.read_text(errors="replace") if debug.exists() else "")
            expected=[(cat,1) for cat in (0,1,3,4,6,9,11,15,16)]+[(6,2),(9,2)]
            out["checks"]["exact_crc_only_interface_categories"]={"pass":sorted(tuple(map(int,r)) for r in rows)==sorted(expected)}
            out["synthetic_categories"]=rows
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,"crc_interface_categories",0)]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"CRC interface observer fixture differs"
