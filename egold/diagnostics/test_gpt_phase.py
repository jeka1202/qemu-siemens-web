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
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,N,bitop

def verify(binary,board,kind):
    out={"synthetic":True,"case":kind,"checks":{}}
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
                # Two independent fixtures, each one normal guest execution to
                # its own final breakpoint; no mid-run debugger stops.
                T4=0xfe44;T4CON=0xff44;T6=0xfe48;T6CON=0xff48
                STOP=7
                def program(start,words):
                    binary_data=b"".join(w.to_bytes(2,"little") for w in words)
                    for i in range(0,len(binary_data),512):
                        part=binary_data[i:i+512]
                        assert t(f"write 0x{start+i:x} {len(part)} 0x{part.hex()}")=="OK"
                    assert rw(start)==words[0] and rw(start+len(binary_data)-2)==words[-1]
                def execute(name,start,words):
                    out["stage"]=name+" program"
                    program(start,words+N)
                    end=start+2*len(words)
                    ww(T4CON,STOP);ww(T4,0);ww(T6CON,0);ww(T6,0)
                    # T6 counts the oscillator divided by 4 * 128 independently.
                    ww(T6CON,0x47)
                    reg(0x10,start,4);assert rsp(gs,f"Z0,{end:x},2")=="OK"
                    out["stage"]=name+" execute"
                    stop=rsp(gs,"c")
                    if get(0x10)!=end:raise RuntimeError("Guest fixture did not retire")
                    out["stage"]=name+" sample"
                    ww(T6CON,0);count=rw(T4);time_count=rw(T6)
                    assert rsp(gs,f"z0,{end:x},2")=="OK"
                    return count,time_count
                # Each NOP at icount shift 7 represents 128 virtual ns.
                # 40 NOP = 5.12 us; timer tick nominal 39.38 us.
                enable=bitop(T4CON,6,True);disable=bitop(T4CON,6,False)
                words=enable+N*4000+disable if kind=="continuous" else (enable+N*40+disable+N*40)*100
                # Stop reference timer in the guest before debugger stop;
                # icount can warp to pending timer while debugger is paused.
                words+=bitop(T6CON,6,False)
                count,t6=execute(kind,0x20000,words)
                t6_nominal=1_000_000_000*4*128/26_000_000
                out["timing"]={"t6_ticks":t6,"nominal_t4_tick_ns":1_000_000_000*8*128/26_000_000,
                               "nominal_t6_tick_ns":t6_nominal,"short_run_ns":41*128,
                               "sliced_active_ns":4100*128}
                if kind=="continuous":
                    expected=4001*128*26_000_000/(1_000_000_000*8*128)
                    check("continuous control advances at configured rate",count,abs(count-expected)<=2 and count>0)
                    check("continuous independent clock",t6,abs(t6-4002*128/t6_nominal)<=2)
                else:
                    check("sliced independent clock",t6,abs(t6-8200*128/t6_nominal)<=2)
                    check("individual runs shorter than one tick",41*128,41*128<out["timing"]["nominal_t4_tick_ns"])
                    check("combined run time spans multiple ticks",4100*128,4100*128>2*out["timing"]["nominal_t4_tick_ns"])
                    check("physical prescaler phase survives stops",count,count>0)
                    expected=4100*128*26_000_000/(1_000_000_000*8*128)
                    check("sliced counts only active duration",count,abs(count-expected)<=2)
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
    result=[verify(a.qemu,a.board,k) for k in ("continuous","sliced")];s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert all(x["pass"] for x in result),"GPT physical prescaler-phase test failed"
