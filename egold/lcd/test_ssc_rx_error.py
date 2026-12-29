#!/usr/bin/env python3
"""Independent SSC receive-overrun test using synthetic master loopback.
Infineon C167CR User's Manual 12-15: an unread receive buffer overwritten
sets SSCRE (bit9), with SSCEIR only when SSCREN was configured. Reading
the buffer does not clear the flag; software clears it. PMB7850 has a
closely related SSC, so this is a documented derivative-based test,
not a physical C55 capture or a firmware test.
"""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"));sys.path.insert(0,str(base/"nor"));sys.path.insert(0,str(base/"boot"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def run(binary,board,ren):
    out={"synthetic":True,"receive_error_enabled":ren,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
        "-display","none","-monitor","none","-serial","none","-S","-nic","none",
        "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
        "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
        "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(name,actual,expected):out["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
                assert rsp(gs,"P21=8016")=="OK"
                ww(0xf300,0xff0d);assert rsp(gs,"P10=00f30000")=="OK"
                CON=0xffb2;BR=0xf0b4;TB=0xf0b0;RB=0xf0b2;ERRIC=0xff76;RE=0x0200
                ww(CON,0);ww(BR,3);ww(ERRIC,0)
                # Eight bits, MSB, master, internal loopback.
                ww(CON,0xc097|(RE if ren else 0))
                def transfer(v):
                    ww(TB,v)
                    if not rw(CON)&0x1000:raise RuntimeError("SSC did not begin")
                    q.call("cont");time.sleep(.008);q.call("stop")
                    if rw(CON)&0x1000:raise RuntimeError("SSC unfinished")
                transfer(0x35)
                check("first frame no receive error",rw(CON)&RE,0)
                transfer(0x6a)
                check("second unread frame latches receive error",rw(CON)&RE,RE)
                check("error interrupt follows configured enable",rw(ERRIC)&0x80,0x80 if ren else 0)
                check("new frame overwrites unread previous RX",rw(RB)&255,0x6a)
                check("buffer read does not clear receive error",rw(CON)&RE,RE)
                ww(CON,rw(CON)&~RE);ww(ERRIC,0)
                check("software clears receive error",rw(CON)&RE,0)
                transfer(0x12);check("third loopback data",rw(RB)&255,0x12)
                transfer(0x34);check("read between frames prevents overrun",rw(CON)&RE,0)
                check("read-between-frame interrupt clear",rw(ERRIC)&0x80,0)
                check("fourth loopback data",rw(RB)&255,0x34)
                # UM 12-4: SSCCON writes target the register bank selected
                # by the old enable state, even on the disabling write.
                # The operational low nibble is not the programmed width.
                ww(CON,0x4000)
                check("disable retains programmed width and loopback",rw(CON)&0x0fff,0x0097|(RE if ren else 0))
                # A second write in programming mode is allowed to change it.
                ww(CON,0x408f)
                check("programming write updates configuration",rw(CON)&0x0fff,0x008f)
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.seek(0);out["log_tail"]=log.read()[-500:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(x["pass"] for x in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,x) for x in (False,True)]
    s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert all(x["pass"] for x in result),"SSC documented receive-overrun behavior differs"
