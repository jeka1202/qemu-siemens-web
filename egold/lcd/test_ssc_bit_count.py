#!/usr/bin/env python3
"""SSC operational bit counter candidate from C167CR User's Manual 12-4.
The public derivative manual documents shifting count changing for each bit.
Only test that it advances during a deliberately slow, synthetic loopback
frame; no physical PMB7850 count direction or idle value is asserted.
"""
import argparse,json,pathlib,subprocess,tempfile,sys
base=pathlib.Path(__file__).resolve().parent.parent
for d in ("windows","nor","boot"):sys.path.insert(0,str(base/d))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def verify(binary,board):
    out={"synthetic":True,"checks":{},"samples":[]}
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
                gs.settimeout(10);q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(n,v):out["checks"][n]=bool(v)
                CON,BR,TB,RB=0xffb2,0xf0b4,0xf0b0,0xf0b2
                assert rsp(gs,"P21=8016")=="OK"
                assert rsp(gs,"P15=0300")=="OK"
                assert rsp(gs,"P19=00fa")=="OK"
                # A single guest sequence initiates the transfer, samples
                # its public control register and saves synthetic results.
                # Do not let debugger handoffs advance peripheral timers.
                def mov_out(r,a):return (0xf6|((0xf0+r)<<8),a)
                def mov_in(r,a):return (0xf2|((0xf0+r)<<8),a)
                def mov_imm(r,v):return (0xe0|(r<<8)|(v<<12),)
                start=0x40000;words=mov_imm(4,5)+mov_out(4,TB)
                points=(0,800,1600,6000);previous=0
                for i,n in enumerate(points):
                    words+=(0xcc,)*(n-previous)+mov_in(5,CON)+mov_out(5,0xf740+2*i)
                    previous=n
                end=start+2*len(words)
                data=b"".join(w.to_bytes(2,"little") for w in words+(0xcc,))
                for idx in range(0,len(data),512):
                    part=data[idx:idx+512]
                    assert t(f"write 0x{start+idx:x} {len(part)} 0x{part.hex()}")=="OK"
                assert rw(start)==words[0]
                assert rsp(gs,"P10="+start.to_bytes(4,"little").hex())=="OK"
                ww(CON,0);ww(BR,511);ww(CON,0xc097)
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                rsp(gs,"c")
                actual=int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")
                if actual!=end:raise RuntimeError("fixture did not retire")
                for i,n in enumerate(points):
                    v=rw(0xf740+2*i)
                    out["samples"].append({"instructions":n,"busy":bool(v&0x1000),"count":v&15})
                rows=out["samples"]
                check("slow frame busy at all interior samples",all(x["busy"] for x in rows[:3]))
                check("operational bit count changes during shift",len({x["count"] for x in rows[:3]})==3)
                check("frame completes",not rows[3]["busy"])
                out["synthetic_tx"]=rw(TB)&255;out["synthetic_rx"]=rw(RB)&255
                check("loopback data preserved",out["synthetic_tx"]==5 and out["synthetic_rx"]==5)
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
    out["pass"]=bool(out["checks"]) and all(out["checks"].values()) and "harness_error" not in out
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    r=verify(a.qemu,a.board);s=json.dumps(r,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert r["pass"],"SSC operational shift count does not vary"
