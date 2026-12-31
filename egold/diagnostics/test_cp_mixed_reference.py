#!/usr/bin/env python3
"""Physical C60 mixed CP operand stages from egold-dev/unit/cpu-memory (9e24b5fd).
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

                # Independent values and instructions taken from pinned physical
                # C166S cpu-memory/test.c, kernels.S; no phone firmware.
                for addr,v in [(0xfa08,0xae7f),(0xfa0a,0xb1d6),(0xfa0c,0xfbb4),(0xfa0e,0xfbb0),
                               (0xfc08,0xa471),(0xfc0a,0x9f58),(0xfc0c,0xfbb8),(0xfc0e,0xfbb0),
                               (0xfbb0,0x5a5a),(0xfbb4,0),(0xfbb6,0x5a5a),(0xfbb8,0),
                               (0xfe0e,0xffff),(0xfe0c,0)]:
                    ww(addr,v)
                cases={
                    "add":(1,(0x4500,),[(0xfc08,(0xa471+0xb1d6)&0xffff)]),
                    "add_immediate":(1,(0xf406,0x1234),[(0xfc08,(0xae7f+0x1234)&0xffff)]),
                    "cmpi":(1,(0x5480,),[(0xfc08,0xae80)]),
                    "bmov":(1,(0xf54a,0x21f4),[(0xfc08,0xa473)]),
                    "store":(1,(0x46b8,),[(0xfbb4,0xa471)]),
                    "copy":(1,(0x67d8,),[(0xfbb8,0x5a5a),(0xfc0c,0xfbba)]),
                    "load_displaced":(0,(0x46d4,2),[(0xfc08,0x5a5a)]),
                    "mulu_first":(0,(0x451b,),[(0xfe0e,0x205a),(0xfe0c,0x6607)]),
                    "mulu_second":(1,(0x451b,),[(0xfe0e,0xb406),(0xfe0c,0x6663)]),
                    "mul_first":(0,(0x450b,),[(0xfe0c,0x22c0)]),
                    "divu":(0,(0x505b,),[(0xfe0c,0xffff-0x9f58)]),
                }
                gap,op,expected=cases[kind]
                # Guest explicitly sets both banks, then drains the old-bank
                # window before the tested transition, as in physical kernels.
                main=(0x08e6,0xfa00)+N*2+(0x08e6,0xfc00)+N*gap+op+N*3
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK";out["stop"]=rsp(gs,"c")[:32]
                check("main completes",get(0x10),end)
                for addr,val in expected:check("synthetic readback %04x"%addr,rw(addr),val)
                check("new bank committed",get(0x19),0xfc00)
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
    result=[run(a.qemu,a.board,k,0) for k in ("add","add_immediate","cmpi","bmov","store","copy","load_displaced","mulu_first","mulu_second","mul_first","divu")]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"Physical mixed CP operand stages differ"
