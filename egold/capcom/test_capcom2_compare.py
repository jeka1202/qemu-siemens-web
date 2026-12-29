#!/usr/bin/env python3
"""CAPCOM2 CC22 mode0 synthetic comparison, one fresh VM per case.
The C167 derivative map is an explicit hardware candidate. No handset
firmware is loaded. Only the interrupt request flag is observed.
"""
import argparse,json,pathlib,subprocess,tempfile,sys
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"diagnostics"))
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,bitop,mov_in,mov_out,mov_imm,N

def verify(binary,board,mode,run):
    out={"synthetic":True,"mode":mode,"run_timer":run,"checks":{}}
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
                out["stage"]="setup"
                reg(0x21,0x1680);reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                ww(0xff20,0);ww(0xf052,0);ww(0xf056,0);ww(0xfe6c,1000)
                ww(0xff24,(mode<<8)|0x0800);ww(0xf16c,0)
                for a in (0xf740,0xf742,0xf744):ww(a,0xbeef)
                w=bitop(0xff20,14,True) if run else N
                w+=N*1000+mov_in(4,0xf16c)+mov_out(4,0xf740)
                w+=N*3000+mov_in(4,0xf16c)+mov_out(4,0xf742)
                w+=mov_imm(4,0)+mov_out(4,0xf16c)+N*1000+mov_in(4,0xf16c)+mov_out(4,0xf744)
                w+=bitop(0xff20,14,False)
                start=0x40000;end=start+2*len(w)
                data=b"".join(x.to_bytes(2,"little") for x in w+N)
                for idx in range(0,len(data),512):
                    part=data[idx:idx+512];assert t(f"write 0x{start+idx:x} {len(part)} 0x{part.hex()}")=="OK"
                assert rw(start)==w[0]
                reg(0x10,start,4);assert rsp(gs,f"Z0,{end:x},2")=="OK"
                out["stage"]="execution"
                rsp(gs,"c")
                if int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")!=end:raise RuntimeError("fixture did not retire")
                out["stage"]="observation"
                samples=[rw(a) for a in (0xf740,0xf742,0xf744)]
                out["timer_count"]=rw(0xf052)
                check("all three samples written",all(x!=0xbeef for x in samples),True)
                check("timer advances only when enabled",out["timer_count"]>0,run)
                check("request before match",samples[0]&0x80,0)
                check("request after equality with IE clear",samples[1]&0x80,0x80 if mode==4 and run else 0)
                check("no repeated request after clear",samples[2]&0x80,0)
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
    result=[verify(a.qemu,a.board,mode,run) for mode,run in ((4,True),(0,True),(4,False))]
    s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert all(x["pass"] for x in result),"CAPCOM2 mode0 compare request differs"
