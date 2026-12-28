#!/usr/bin/env python3
"""Synthetic native test of RTDMA counter, programmed compare IRQs and stop."""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
for p in ("windows","nor","boot"):sys.path.insert(0,str(base/p))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def verify(binary,board):
    report={"synthetic":True,"checks":{}}
    ps=set()
    while len(ps)<3:ps.add(port())
    qp,tp,gp=ps
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL"]
    with tempfile.TemporaryDirectory() as d:
        with (pathlib.Path(d)/"qemu.log").open("w+b") as log:
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def rw(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                    def ww(addr,val):t(f"writew 0x{addr:x} 0x{val:x}")
                    def check(name,actual,expected):
                        report["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
                    def run_for(seconds):
                        q.call("cont");time.sleep(seconds);q.call("stop")
                    # XBUS window 1 at E000, 2 KiB. No flash firmware present.
                    ww(0xf016,0x0e03);ww(0xf116,0x14bf)
                    check("TPU ID unchanged",rw(0xe008),0xaf01)
                    check("default overflow",rw(0xe022),9999)
                    ww(0xe060,0);ww(0xe048,0x20);ww(0xe022,9999)
                    ww(0xe024,2500);ww(0xe026,7500)
                    check("compare0 readback",rw(0xe024),2500)
                    check("compare1 readback",rw(0xe026),7500)
                    ww(0xf186,0);ww(0xf18e,0)
                    check("no compare0 IRQ before start",rw(0xf186)&0x80,0)
                    check("no compare1 IRQ before start",rw(0xf18e)&0x80,0)
                    # Tiny real C166 instruction loop in internal IRAM.
                    ww(0xf300,0xff0d)
                    assert rsp(gs,"P10="+(0xf300).to_bytes(4,"little").hex())=="OK"
                    ww(0xe060,3)
                    run_for(.03)
                    check("programmed IRQ64 pending",rw(0xf186)&0x80,0x80)
                    check("programmed IRQ65 pending",rw(0xf18e)&0x80,0x80)
                    check("counter within frame",0<=rw(0xe034)<=9999,True)
                    ww(0xe020,4999)
                    check("correction deferred until frame wrap",rw(0xe022),9999)
                    run_for(.03)
                    check("corrected overflow at frame boundary",rw(0xe022),4999)
                    ww(0xe060,0);frozen=rw(0xe034)
                    ww(0xf186,0);ww(0xf18e,0)
                    run_for(.02)
                    check("stopped counter holds",rw(0xe034),frozen)
                    check("no IRQ while stopped",rw(0xf186)&0x80 or rw(0xf18e)&0x80,0)
                    # Masked second compare must not assert its ITC request.
                    ww(0xe022,9999);ww(0xe024,0);ww(0xe026,9000)
                    ww(0xe060,1)
                    run_for(.03)
                    check("frame-boundary compare0 IRQ",rw(0xf186)&0x80,0x80)
                    check("compare1 masked",rw(0xf18e)&0x80,0)
                    q.call("quit")
            except Exception as e:report["error"]=repr(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                log.seek(0);report["synthetic_log_tail"]=log.read()[-1500:].decode(errors="replace")
    report["pass"]=not report.get("error") and bool(report["checks"]) and all(x["pass"] for x in report["checks"].values())
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--report",type=pathlib.Path,required=True)
    a=p.parse_args()
    r=verify(a.qemu,a.board)
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert r["pass"],"TPU hardware regression not verified"
