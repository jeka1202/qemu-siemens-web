#!/usr/bin/env python3
"""Independent physical-reference GPT4 prescaler retention test.

Reference: siemens-mobile-hacks/egold-dev unit/gpt/test.c,
test_running_changes, commit 36b50f198be6b5c96657ab8e8f015e04610c241f.
Physical test: 100 alternating 5-us running/stopped windows, each shorter
than the slowest T4 tick; a nonzero result proves prescaler phase retention.
This fixture uses the same programmed timer and synthetic NOPs, no firmware,
power override, or external connection. A continuous-duration control and
measured virtual time guard against a bad timing harness.
"""
import argparse,json,pathlib,re,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,N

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
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def vtime():
                    m=re.search(r"virtual_ns=(-?\d+)",q.hmp("info registers"))
                    if not m:raise RuntimeError("Missing virtual clock diagnostic")
                    return int(m.group(1))
                def check(name,actual,condition):out["checks"][name]={"actual":actual,"pass":bool(condition)}
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                # Use documented CGU GPT oscillator (26 MHz), not divided by four.
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf);ww(0xefda,0x0200)
                check("26 MHz GPT source selected",rw(0xefda),bool(rw(0xefda)&0x200))
                ww(0xff42,0) # GPT1 BPS1=8, no T3 run.
                start=0xf300;end=start+80
                for addr in range(start,end+2,2):ww(addr,N[0])
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                def chunk():
                    reg(0x10,start,4);rsp(gs,"c")
                    if get(0x10)!=end:raise RuntimeError("NOP chunk did not retire")
                T4=0xfe44;T4CON=0xff44;STOP=7;RUN=0x47
                ww(T4CON,STOP);ww(T4,0)
                ww(T4CON,RUN);before=vtime()
                for _ in range(100):chunk()
                active_ns=vtime()-before
                ww(T4CON,STOP);continuous=rw(T4)
                expected=active_ns*26_000_000/(1_000_000_000*8*128)
                check("continuous control advances at configured rate",continuous,abs(continuous-expected)<=2 and continuous>0)
                ww(T4,0);before=vtime()
                spans=[]
                for _ in range(100):
                    ww(T4CON,RUN);a=vtime();chunk();spans.append(vtime()-a)
                    ww(T4CON,STOP);held=rw(T4);chunk()
                    if rw(T4)!=held:raise RuntimeError("Counter advanced while stopped")
                sliced=rw(T4)
                out["timing"]={"continuous_ns":active_ns,"active_total_ns":sum(spans),
                               "short_run_min_ns":min(spans),"short_run_max_ns":max(spans),
                               "nominal_tick_ns":1_000_000_000*8*128/26_000_000,
                               "total_sequence_ns":vtime()-before}
                check("individual runs shorter than one tick",max(spans),0<min(spans)<=max(spans)<out["timing"]["nominal_tick_ns"])
                check("combined run time spans multiple ticks",sum(spans),sum(spans)>2*out["timing"]["nominal_tick_ns"])
                check("physical prescaler phase survives stops",sliced,sliced>0)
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
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=verify(a.qemu,a.board);s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert result["pass"],"GPT physical prescaler-phase test failed"
