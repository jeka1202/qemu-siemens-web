#!/usr/bin/env python3
"""Fresh synthetic machine for CAPCOM overdue reload/stop boundaries."""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
for p in ("windows","nor","boot"):sys.path.insert(0,str(base/p))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp
def verify(binary,board):
    report={"synthetic":True,"checks":{},"samples":[]}
    ps=set()
    while len(ps)<3:ps.add(port())
    qp,tp,gp=ps
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL"]
    with tempfile.TemporaryDirectory() as d:
        with (pathlib.Path(d)/"private.log").open("w+b") as log:
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def check(name,actual,expected):
                        report["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
                    ww(0xf300,0xff0d)
                    assert rsp(gs,"P10="+(0xf300).to_bytes(4,"little").hex())=="OK"
                    ww(0xff50,0);ww(0xff9c,0);ww(0xff9e,0)
                    ww(0xfe54,0xf000);ww(0xfe50,0xf000)
                    ww(0xfe56,0xf800);ww(0xfe52,0xf800)
                    ww(0xff50,0x4040)
                    for i in range(24):
                        q.call("cont");time.sleep(.002+(i%5)*.001);q.call("stop")
                        report["samples"].append([rw(0xfe50),rw(0xfe52),rw(0xfe54),rw(0xfe56)])
                    check("reload registers did not reset",all(a[2:]==[0xf000,0xf800] for a in report["samples"]),True)
                    check("all overdue and ordinary reload counts in range",all(a[0]>=0xf000 and a[1]>=0xf800 for a in report["samples"]),True)
                    check("T0 overflow request",rw(0xff9c)&0x80,0x80)
                    check("T1 overflow request",rw(0xff9e)&0x80,0x80)
                    ww(0xff50,0);held=[rw(0xfe50),rw(0xfe52)]
                    q.call("cont");time.sleep(.02);q.call("stop")
                    check("stop retains both counts",[rw(0xfe50),rw(0xfe52)],held)
                    check("reload latches retained after stop",[rw(0xfe54),rw(0xfe56)],[0xf000,0xf800])
                    q.call("quit")
            except Exception as e:report["error"]=type(e).__name__+":"+str(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
    report["pass"]=bool(report["checks"]) and not report.get("error") and all(x["pass"] for x in report["checks"].values())
    return report
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("qemu",type=pathlib.Path);a.add_argument("board",type=pathlib.Path);a.add_argument("--report",type=pathlib.Path,required=True);x=a.parse_args()
    r=verify(x.qemu,x.board);s=json.dumps(r,indent=2);x.report.write_text(s+"\n",encoding="utf-8");print(s);assert r["pass"],"CAPCOM boundary regression failed"
