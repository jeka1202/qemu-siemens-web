#!/usr/bin/env python3
"""Synthetic SSC + PEC completion boundaries; no phone image or guest firmware."""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
for p in ("windows","nor","boot"):sys.path.insert(0,str(base/p))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def trial(binary,board,count,clock_multiplier):
    report={"synthetic":True,"pec_words":count,"ssc_clock_multiplier":clock_multiplier,"checks":{}}
    ps=set()
    while len(ps)<3:ps.add(port())
    qp,tp,gp=ps
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL",
         "-accel","tcg,thread=single"]
    if clock_multiplier!=1:cmd+=["-global",f"pmb7850-cgu.ssc-clock-multiplier={clock_multiplier}"]
    with tempfile.TemporaryDirectory() as d:
        with (pathlib.Path(d)/"qemu.log").open("w+b") as log:
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts);gs.settimeout(8)
                    def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def check(k,a,b):report["checks"][k]={"actual":a,"expected":b,"pass":a==b}
                    def snapshot():return {hex(a):rw(a) for a in (0xffb2,0xff72,0xffa8,0xf180,0xfec4,0xfef2)}
                    # Real C166 instruction self-loop in IRAM, fabricated test data only.
                    assert rsp(gs,"P21=8016")=="OK"
                    ww(0xf300,0xff0d)
                    ww(0xf400,0x0123);ww(0xf402,0x0456)
                    assert rsp(gs,"P10=00f30000")=="OK"
                    assert rsp(gs,"P11=0008")=="OK" # IEN, priority zero
                    ww(0xffb2,0x403b);ww(0xf0b4,0x3ff);ww(0xffb2,0xc03b)
                    # PEC channel 2, EOPINT=1, PT=1, 16-bit words, source increments.
                    ww(0xfce8,0xf400);ww(0xfcea,0xf0b0);ww(0xfed4,0)
                    ww(0xfec4,0xc400);ww(0xfef2,count)
                    ww(0xffa8,0x10);ww(0xf180,0x14) # EOP is observable, not delivered in this fixture.
                    ww(0xff72,0x7a)
                    check("count programmed",rw(0xfef2),count)
                    check("no EOP before transfer",rw(0xffa8)&0x20,0)
                    assert rsp(gs,"Z0,b4,2")=="OK" # real IRQ45 vector; count is already zero when it wins.
                    ww(0xf0b0,0x0abc) # first word; PEC loads count more.
                    check("initial shift is busy before CPU resumes",rw(0xffb2)&0x1000,0x1000)
                    stop=rsp(gs,"c")
                    at=int.from_bytes(bytes.fromhex(rsp(gs,"g"))[32:36],"little")
                    report["tx_irq_pc"]=hex(at);report["at_tx_irq"]=snapshot()
                    check("normal TX IRQ after PEC",stop.startswith("T") and at==0xb4,True)
                    check("PEC count zero",rw(0xfef2),0)
                    check("EOP subnode pending",rw(0xffa8)&0x30,0x30)
                    check("EOP ITC request pending",rw(0xf180)&0x80,0x80)
                    report["busy_at_delivered_tx_irq"]=bool(rw(0xffb2)&0x1000) # CPU delivery latency may span final edge.
                    # Synthetic fixture stops handling TX IRQ. Resume the loop to finish last word.
                    rsp(gs,"z0,b4,2");ww(0xff72,0)
                    assert rsp(gs,"P11=0008")=="OK"
                    assert rsp(gs,"P10=00f30000")=="OK"
                    rsp(gs,"D");q.call("cont");time.sleep(.015);q.call("stop")
                    report["after_serial_idle"]=snapshot()
                    check("SSC busy clears when final word clocks end",rw(0xffb2)&0x1000,0)
                    check("SSC still enabled after fixture run",rw(0xffb2)&0x8000,0x8000)
                    check("EOP subnode remains until software clears",rw(0xffa8)&0x30,0x30)
                    ww(0xffa8,0x10)
                    check("software clears EOP subnode",rw(0xffa8)&0x20,0)
                    q.call("quit")
            except Exception as e:report["error"]=type(e).__name__
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
    report["pass"]=not report.get("error") and bool(report["checks"]) and all(x["pass"] for x in report["checks"].values())
    return report
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--report",type=pathlib.Path,required=True);p.add_argument("--ssc-clock-multiplier",type=int,choices=(1,2),default=1)
    a=p.parse_args();r={"synthetic":True,"trials":[trial(a.qemu,a.board,n,a.ssc_clock_multiplier) for n in (1,2)]}
    r["pass"]=all(x["pass"] for x in r["trials"]);s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert r["pass"],"SSC PEC fixture failed"
