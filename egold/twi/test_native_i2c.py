#!/usr/bin/env python3
"""Exercise original upstream PMB7850 I2C and D0950 hardware models.
Synthetic CPU fixture, no handset firmware, no manufactured target reply.
"""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
for name in ("windows","nor","boot"):sys.path.insert(0,str(base/name))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def verify(binary,board):
    out={"synthetic":True,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL","-accel","tcg,thread=single,tb-size=32"]
    with tempfile.TemporaryDirectory() as tmp:
        with (pathlib.Path(tmp)/"private.log").open("w+b") as log:
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def check(name,got,want):out["checks"][name]={"actual":got,"expected":want,"pass":got==want}
                    # Route the documented native module window and set
                    # the real open-drain SDA mode. P6.12/P6.13 wire D0950.
                    ww(0xf01a,0x0ec1);ww(0xf11a,0x14bf)
                    ww(0xf09c,rw(0xf09c)|0x40)
                    check("I2C module ID",rw(0xec08),0x00a3)
                    check("I2C status reset",rw(0xec12)&0xf,0)
                    ww(0xec10,0x0700);ww(0xec18,0x10)
                    check("8-bit control",rw(0xec10)&0x0f00,0x0700)
                    check("clock divider",rw(0xec18)&0x3f,0x10)
                    # Run CPU kernel from synthetic IRAM, no phone image.
                    ww(0xf300,0xff0d)
                    assert rsp(gs,"P10="+(0xf300).to_bytes(4,"little").hex())=="OK"
                    def transfer(words):
                        ww(0xec12,0)
                        for n,word in enumerate(words):ww(0xec80+2*n,word)
                        ww(0xec14,len(words)-1)
                        ww(0xec12,1)
                        busy=rw(0xec12)&1
                        q.call("cont")
                        time.sleep(.03)
                        q.call("stop")
                        return busy,rw(0xec12)&0xf
                    # Register zero is the upstream hardware-measured
                    # D0950 identification register. No protected handset data.
                    busy,status=transfer((0x162,0x00,0x163))
                    check("transfer busy after start",busy,1)
                    check("native PMIC transfer done+RXRDY",status,6)
                    check("native D0950 reset identification",rw(0xec16)&0xff,0x91)
                    _,status=transfer((0x166,))
                    check("unconnected slave returns NACK",status,0x0a)
                    ww(0xec10,0x0780)
                    check("controller RESET clears status",rw(0xec12)&0xf,0)
                    q.call("quit")
            except Exception as e:out["error"]=type(e).__name__+":"+str(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                # Test only our synthetic register fixture; no firmware data.
                log.seek(0);out["log_tail"]=log.read()[-1200:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and not out.get("error") and all(x["pass"] for x in out["checks"].values())
    return out

if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("qemu",type=pathlib.Path);a.add_argument("board",type=pathlib.Path);a.add_argument("--report",type=pathlib.Path,required=True);x=a.parse_args()
    r=verify(x.qemu,x.board);s=json.dumps(r,indent=2);x.report.write_text(s+"\n",encoding="utf-8");print(s);assert r["pass"],"Native I2C fixture failed"
