#!/usr/bin/env python3
"""Verify opt-in PMB7850 T8 preload hypothesis with synthetic inputs.
Generic derivative behavior remains the default. Explicit timer writes and
later stop/start do not get overridden. No real firmware is loaded.
"""
import argparse,json,pathlib,subprocess,tempfile,sys
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"diagnostics"))
from test_itc_physical import QMP,connect_tcp,port,qtest

def verify(binary,board,enabled,explicit):
    out={"synthetic":True,"candidate_enabled":enabled,"explicit_count":explicit,"checks":{}}
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL"]
    if enabled:cmd+=["-global","pmb7850-capcom1.capcom2-reload-on-first-start=on"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(n,a,b):out["checks"][n]={"actual":a,"expected":b,"pass":a==b}
                ww(0xff20,0);ww(0xf056,0xff80)
                if explicit:ww(0xf052,0x1234)
                check("stopped counter does not preload",rw(0xf052),0x1234 if explicit else 0)
                ww(0xff20,0x4700);expected=0x1234 if explicit else 0xff80 if enabled else 0
                check("first start follows selected candidate",rw(0xf052),expected)
                ww(0xff20,0);ww(0xf056,0xff00);ww(0xff20,0x4700)
                check("restart preserves previous counter",rw(0xf052),expected)
                ww(0xff50,0);ww(0xfe56,0xaaaa);ww(0xff50,0x4700)
                check("CAPCOM1 remains unaffected",rw(0xfe52),0)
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
    result=[verify(a.qemu,a.board,e,x) for e,x in ((False,False),(True,False),(True,True))]
    s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert all(x["pass"] for x in result),"CAPCOM2 preload hypothesis test differs"
