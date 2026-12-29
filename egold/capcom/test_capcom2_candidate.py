#!/usr/bin/env python3
"""Independent CAPCOM2 candidate test, no handset firmware.
Two identically configured timers count the same guest interval. The C167
derivative addresses are a board hypothesis, not a physical PMB7850 proof.
"""
import argparse,json,pathlib,subprocess,tempfile,sys
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"diagnostics"))
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,bitop,mov_in,mov_out,mov_imm,N

def verify(binary,board):
    out={"synthetic":True,"checks":{}}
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
                gs.settimeout(12);q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(n,a,b):out["checks"][n]={"actual":a,"expected":b,"pass":a==b}
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                reg(0x21,0x1680);reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                ww(0xfe8e,0x1357);ww(0xfe6c,0x2468)
                check("CAPCOM1 CC7 remains distinct",rw(0xfe8e),0x1357)
                check("candidate CAPCOM2 CC22 storage",rw(0xfe6c),0x2468)
                ww(0xff50,0);ww(0xff20,0);ww(0xfe52,0);ww(0xf052,0)
                ww(0xfe56,0x1111);ww(0xf056,0x2222)
                check("CAPCOM2 reload independent",rw(0xf056),0x2222)
                start=0x40000
                words=bitop(0xff50,14,True)+bitop(0xff20,14,True)+N*4096+bitop(0xff20,14,False)+bitop(0xff50,14,False)
                end=start+2*len(words)
                data=b"".join(w.to_bytes(2,"little") for w in words+N)
                for idx in range(0,len(data),512):
                    part=data[idx:idx+512];assert t(f"write 0x{start+idx:x} {len(part)} 0x{part.hex()}")=="OK"
                reg(0x10,start,4);assert rsp(gs,f"Z0,{end:x},2")=="OK"
                rsp(gs,"c")
                if int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")!=end:raise RuntimeError("fixture did not retire")
                c1,c2=rw(0xfe52),rw(0xf052)
                out["timers"]={"capcom1":c1,"capcom2":c2}
                check("both timers advance",c1>0 and c2>0,True)
                check("identical divider counts agree",abs(c1-c2)<16,True)
                check("both stopped",rw(0xff50)&0x4000==0 and rw(0xff20)&0x4000==0,True)
                assert rsp(gs,f"z0,{end:x},2")=="OK"
                # Compare mode0 is interrupt-only and latches the request even
                # with its node interrupt disabled. No software request is
                # written by this test; only clear operations are issued.
                def compare_case(mode,run):
                    ww(0xff20,0);ww(0xf052,0);ww(0xf056,0);ww(0xfe6c,1000)
                    ww(0xff24,(mode<<8)|0x0800);ww(0xf16c,0)
                    for a in (0xf740,0xf742,0xf744):ww(a,0xbeef)
                    w=bitop(0xff20,14,True) if run else N
                    w+=N*1000+mov_in(4,0xf16c)+mov_out(4,0xf740)
                    w+=N*3000+mov_in(4,0xf16c)+mov_out(4,0xf742)
                    w+=mov_imm(4,0)+mov_out(4,0xf16c)+N*1000+mov_in(4,0xf16c)+mov_out(4,0xf744)
                    w+=bitop(0xff20,14,False)
                    begin=0x43000;finish=begin+2*len(w)
                    b=b"".join(x.to_bytes(2,"little") for x in w+N)
                    for idx in range(0,len(b),512):
                        part=b[idx:idx+512];assert t(f"write 0x{begin+idx:x} {len(part)} 0x{part.hex()}")=="OK"
                    reg(0x10,begin,4);assert rsp(gs,f"Z0,{finish:x},2")=="OK";rsp(gs,"c")
                    if int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")!=finish:raise RuntimeError("compare fixture did not retire")
                    assert rsp(gs,f"z0,{finish:x},2")=="OK"
                    return [rw(a)&0x80 for a in (0xf740,0xf742,0xf744)]
                check("mode0 match latches one request with IE clear",compare_case(4,True),[0,0x80,0])
                check("disabled compare no request",compare_case(0,True),[0,0,0])
                check("stopped timer no request",compare_case(4,False),[0,0,0])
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
    r=verify(a.qemu,a.board);s=json.dumps(r,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert r["pass"],"CAPCOM2 candidate test failed"
