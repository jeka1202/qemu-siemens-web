#!/usr/bin/env python3
"""Synthetic GPIO I2C: genuine address ACK, data, restart, NACK, shared TWI."""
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
         "-display","none","-serial","none","-monitor","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-gdb",f"tcp:127.0.0.1:{gp}",
         "-qtest-log","NUL","-global","pmb7850-port.p6-i2c=true"]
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
                    ww(0xffcc,0)
                    def drive(scl,sda):
                        ww(0xffce,(0 if scl else 0x1000)|(0 if sda else 0x2000))
                    def read_sda():return bool(rw(0xffcc)&0x2000)
                    def start():
                        drive(0,1);drive(1,1);drive(1,0);drive(0,0)
                    def stop():
                        drive(0,0);drive(1,0);drive(1,1)
                    def write_byte(v):
                        for bit in range(7,-1,-1):
                            d=bool(v&(1<<bit));drive(0,d);drive(1,d);drive(0,d)
                        drive(0,1);drive(1,1);ack=not read_sda();drive(0,1)
                        return ack
                    def read_byte(ack=False):
                        value=0
                        for _ in range(8):
                            drive(0,1);drive(1,1);value=(value<<1)|read_sda();drive(0,1)
                        drive(0,not ack);drive(1,not ack);drive(0,not ack);drive(0,1)
                        return value
                    drive(1,1)
                    check("released SCL and SDA high",rw(0xffcc)&0x3000,0x3000)
                    start();check("D0950 address write ACK",write_byte(0x62),True)
                    check("register index ACK",write_byte(0x03),True)
                    check("data write ACK",write_byte(0x32),True);stop()
                    start();check("D0950 address ACK for pointer",write_byte(0x62),True)
                    check("read pointer ACK",write_byte(0x03),True)
                    start();check("repeated start D0950 read ACK",write_byte(0x63),True)
                    check("GPIO written byte reads back",read_byte(),0x32);stop()
                    start();check("unknown slave NACK",write_byte(0x66),False);stop()
                    # Write from the MMIO TWI transport, read via GPIO.
                    ww(0xf01a,0x0ec1);ww(0xf11a,0x14bf)
                    ww(0xec80,0x162);ww(0xec82,6);ww(0xec84,0xa5)
                    ww(0xec14,2);ww(0xec12,1)
                    ww(0xf300,0xff0d)
                    assert rsp(gs,"P10="+(0xf300).to_bytes(4,"little").hex())=="OK"
                    q.call("cont");time.sleep(.025);q.call("stop")
                    check("MMIO transport completes",rw(0xec12)&0xb,2)
                    start();check("shared pointer address ACK",write_byte(0x62),True)
                    check("shared pointer index ACK",write_byte(6),True)
                    start();check("shared read address ACK",write_byte(0x63),True)
                    check("MMIO-written data visible on GPIO",read_byte(),0xa5);stop()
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
    r=verify(x.qemu,x.board);s=json.dumps(r,indent=2);x.report.write_text(s+"\n",encoding="utf-8");print(s);assert r["pass"],"GPIO I2C regression failed"
