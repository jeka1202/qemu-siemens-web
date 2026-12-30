#!/usr/bin/env python3
"""Compare synthetic byte stores at E806 with neighboring upstream XBUS RAM.
No phone image, guest content, identity or fabricated DSP response.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest

def run(binary,board,enabled):
    out={"candidate":enabled,"synthetic":True,"checks":{}}
    ports=set()
    while len(ports)<2: ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL"]
    if enabled:
        cmd+=["-global","pmb7850-mailbox.egold-shared-command-byte-candidate=on"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def wb(a,v):t(f"writeb 0x{a:x} 0x{v:x}")
                def check(name,a,b):out["checks"][name]={"actual":a,"expected":b,"pass":a==b}
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                # E808 is ordinary adjacent XBUS RAM, not identity word E800.
                for target,is_command in ((0xe808,False),(0xe806,True)):
                    tag="command" if is_command else "ordinary"
                    ww(target,0x1234)
                    check(tag+" aligned word",rw(target),0x1234)
                    wb(target,0x56)
                    check(tag+" low byte",rw(target),0x1256 if is_command and not enabled else 0x5656)
                    ww(target,0x1234)
                    wb(target+1,0x78)
                    check(tag+" high byte",rw(target),0x7834 if is_command and not enabled else 0x7878)
                ww(0xe806,1)
                check("aligned command remains unmodified",rw(0xe806),1)
                check("ordinary neighbor distinct",rw(0xe808),0x7878)
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["synthetic_log_tail"]=log.read()[-1000:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True);a=p.parse_args()
    result=[run(a.qemu,a.board,b) for b in (False,True)]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(r["pass"] for r in result),"shared word candidate or baseline fixture failed"
