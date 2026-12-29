#!/usr/bin/env python3
"""Verify startup identity registers plus previous C60 GPIO and memory tests."""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"))
sys.path.insert(0,str(base/"nor"))
sys.path.insert(0,str(base/"boot"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp


def keypad_path(q):
    queue=["/machine"]
    for _ in range(500):
        if not queue: break
        path=queue.pop(0)
        for item in q.call("qom-list",{"path":path}):
            kind=item.get("type","")
            if not kind.startswith("child<"):continue
            child=path.rstrip("/")+"/"+item["name"]
            if kind=="child<pmb7850-keypad>":return child
            queue.append(child)
    raise RuntimeError("PMB7850 keypad QOM object not found")

def verify(binary,board,native_i2c=False):
    report={"reference":"egold-dev unit/ram-map/test.c","checks":{}}
    ports=set()
    while len(ports)<3: ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-gdb",f"tcp:127.0.0.1:{gp}"]
    with tempfile.TemporaryDirectory() as tmp:
        with (pathlib.Path(tmp)/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def readw(a): return int(t(f"readw 0x{a:x}").split()[1],16)
                    def writew(a,v): t(f"writew 0x{a:x} 0x{v:x}")
                    def syscon(v):
                        assert rsp(gs,"P21="+v.to_bytes(2,"little").hex())=="OK"
                        assert readw(0xff12)==v
                    def check(name,actual,expected):
                        report["checks"][name]={"actual":hex(actual),"expected":hex(expected),"pass":actual==expected}
                    # CS1 PSRAM at 0, 4MiB window so the 2MiB external device mirrors.
                    writew(0xfe18,0x000a);writew(0xff14,0x0480)
                    syscon(0x1680)
                    writew(0x030000,0x1111);writew(0x230000,0x2222)
                    check("high SRAM distinct from external mirror",readw(0x030000),0x1111)
                    check("code space sees high SRAM",readw(0x1030000),0x1111)
                    syscon(0x1280)
                    check("ROMEN off reveals external RAM",readw(0x030000),0x2222)
                    writew(0x030000,0x3333)
                    check("ROMEN off writes external mirror",readw(0x230000),0x3333)
                    syscon(0x1680)
                    check("high SRAM preserves data when hidden",readw(0x030000),0x1111)
                    writew(0x003000,0x2222);writew(0x013000,0x4444)
                    check("ROMs1 on maps low bank to 0x13000",readw(0x013000),0x4444)
                    syscon(0x0680)
                    check("ROMS1 off moves low bank to 0x3000",readw(0x003000),0x4444)
                    check("fixed high SRAM remains mapped",readw(0x030000),0x1111)
                    writew(0x003000,0x5555)
                    syscon(0x1680)
                    check("moved SRAM has same storage",readw(0x013000),0x5555)
                    check("external RAM remains distinct",readw(0x003000),0x2222)
                    # Physical C60 cpu-memory test: F200 is FA00, F5FE is FDFE.
                    # Each mirror must share storage and remain distinct from external RAM.
                    for address,mirror in ((0xfa00,0xf200),(0xfc00,0xf400),(0xfdfe,0xf5fe)):
                        writew(address,0x3377);writew(address+0x200000,0xcc88)
                        check(f"IRAM {mirror:x} reads physical {address:x}",readw(mirror),0x3377)
                        writew(mirror,0x7733)
                        check(f"IRAM {mirror:x} writes physical {address:x}",readw(address),0x7733)
                        check(f"IRAM {mirror:x} code alias",readw(0x1000000+mirror),0x7733)
                        check(f"IRAM {address:x} external RAM stays distinct",readw(address+0x200000),0xcc88)
                    syscon(0x1280)
                    check("core IRAM mirror independent of ROMEN",readw(0xf200),0x7733)
                    syscon(0x1680)
                    # Use the real register bank in FA00 and observe its memory mirror.
                    assert rsp(gs,"P19=00fa")=="OK"
                    assert rsp(gs,"P0=7856")=="OK"
                    check("CP FA00 register bank aliases F200",readw(0xf200),0x5678)
                    writew(0xf202,0x1357)
                    check("mirror writes visible in R1",int.from_bytes(bytes.fromhex(rsp(gs,"p1")),"little"),0x1357)
                    assert rsp(gs,"P19=00fc")=="OK"
                    # Above the 0x50000 SRAM boundary, 2MiB PSRAM alias works.
                    writew(0x050000,0xa55a)
                    check("outside SRAM is external",readw(0x250000),0xa55a)
                    # C166SV1 documented SCXT reg,mem erratum. SCXT R1,SP
                    # pushes the original R1 and loads the *decremented* SP.
                    code=0xf300
                    writew(code,0xf1d6);writew(code+2,0xfe12)
                    def setreg(index,val,size=2):
                        assert rsp(gs,f"P{index:x}="+val.to_bytes(size,"little").hex())=="OK"
                    def getreg(index):
                        return int.from_bytes(bytes.fromhex(rsp(gs,f"p{index:x}")),"little")
                    syscon(0x1680)
                    setreg(0x19,0xfc00);setreg(0x1a,0xfc00);setreg(0x15,3)
                    setreg(1,0x1234);setreg(0x10,code,4)
                    rsp(gs,"s")
                    check("SCXT SP loads post-decrement SP",getreg(1),0xfbfe)
                    check("SCXT preserves old register on stack",readw(0xfbfe),0x1234)
                    check("SCXT decrements SP once",getreg(0x1a),0xfbfe)
                    # Same encoded address, different physical page: no erratum.
                    writew(0x4fe12,0x4567)
                    setreg(0x1a,0xfc00);setreg(0x15,0x13);setreg(1,0xabcd);setreg(0x10,code,4)
                    rsp(gs,"s")
                    check("SCXT remapped memory unaffected",getreg(1),0x4567)
                    check("SCXT remapped stack push",readw(0xfbfe),0xabcd)
                    setreg(0x15,3)
                    # The firmware's board check is read from physically routed
                    # port inputs, not a forced register return.
                    check("P3.10 board pull high",readw(0xffc4)&0x400,0x400)
                    check("P7.10 board pull high",readw(0xffd0)&0x400,0x400)
                    check("P7.12 board pull low",readw(0xffd0)&0x1000,0)
                    check("P8.14 board pull low",readw(0xffd4)&0x4000,0)
                    writew(0xffd0,0);writew(0xffd2,0x400)
                    check("P7.10 output overrides pull",readw(0xffd0)&0x400,0)
                    writew(0xffd0,0x400)
                    check("P7.10 output toggles",readw(0xffd0)&0x400,0x400)
                    writew(0xffd2,0);writew(0xffd0,0)
                    check("P7.10 input restores pull",readw(0xffd0)&0x400,0x400)
                    # Actual firmware programs XBUS window2 at E800 (1 KiB).
                    writew(0xf018,0x0e82)
                    writew(0xf118,0x14bf)
                    check("experimental E800 startup ID",readw(0xe800),0x1203)
                    writew(0xe800,0)
                    check("E800 startup ID read-only",readw(0xe800),0x1203)
                    check("documented SSC ID",readw(0xf044),0x4503)
                    check("documented CAPCOM1 ID",readw(0xffec),0x5001)
                    check("documented CAPCOM2 ID",readw(0xffee),0x5001)
                    # RTC access must follow the actual C60 clock control handshake.
                    check("RTC default asynchronous mode",readw(0xf1cc),3)
                    writew(0xf0c8,0x1c)
                    check("RTC sync access status",readw(0xf1cc),0x8003)
                    writew(0xf0cc,0x13c4);writew(0xf0ce,0x0068)
                    check("RTC reload low",readw(0xf0cc),0x13c4)
                    check("RTC reload high",readw(0xf0ce),0x0068)
                    writew(0xf0d0,0xf000);writew(0xf0d2,0xf000)
                    check("RTC T14 reload",readw(0xf0d0),0xf000)
                    writew(0xf0d4,0);writew(0xf0d6,0)
                    writew(0xf1cc,2)
                    check("RTC stop register",readw(0xf1cc),0x8002)
                    # Real CPU executes a tiny self-loop while virtual RTC advances.
                    code=0xf300
                    writew(code,0xff0d)
                    setreg(0x10,code,4)
                    writew(0xf1cc,3)
                    q.call("cont");time.sleep(.25);q.call("stop")
                    measured=readw(0xf0d2)
                    report["checks"]["RTC T14 advances on virtual time"]={"actual":hex(measured),"pass":measured!=0xf000}
                    writew(0xf1cc,2)
                    held=readw(0xf0d2)
                    q.call("cont");time.sleep(.05);q.call("stop")
                    check("RTC stopped timer retains count",readw(0xf0d2),held)
                    writew(0xf0c8,0x0c)
                    check("RTC asynchronous ACCPOS cleared",readw(0xf1cc),2)
                    writew(0xf0d0,0xdead)
                    check("RTC rejects unsynchronized writes",readw(0xf0d0),0xf000)
                    # XBUS mailbox only acknowledges observed startup commands,
                    # and only after EF3A select and F1B2 trigger, in virtual time.
                    writew(0xf014,0x0ef0);writew(0xf114,0x14bf)
                    for cmd in (1,3,4,8,0xa,0xb):
                        writew(0xe806,cmd)
                        check(f"mailbox {cmd} before submit",readw(0xe806),cmd)
                        writew(0xef3a,1);writew(0xf1b2,1);writew(0xf1b2,0)
                        check(f"mailbox {cmd} pending",readw(0xef3e)&1,1)
                        q.call("cont");time.sleep(.025);q.call("stop")
                        check(f"mailbox {cmd} completes",readw(0xe806),0x8000|cmd)
                        check(f"mailbox {cmd} busy clears",readw(0xef3e)&1,0)
                    writew(0xe806,0x1234)
                    writew(0xef3a,1);writew(0xf1b2,1);writew(0xf1b2,0)
                    q.call("cont");time.sleep(.025);q.call("stop")
                    check("unsupported command is not faked",readw(0xe806),0x1234)
                    # Exercise the same mapped native I2C controller with
                    # the real D0950 identification read rather than the
                    # removed shadow register fixture.
                    if native_i2c:
                        writew(0xf01a,0x0ec1);writew(0xf11a,0x14bf)
                        writew(0xf09c,readw(0xf09c)|0x40)
                        writew(0xec10,0x0700);writew(0xec18,0x10)
                        writew(0xec80,0x162);writew(0xec82,0);writew(0xec84,0x163)
                        writew(0xec14,2);writew(0xec12,1)
                        check("native I2C busy before transaction",readw(0xec12)&1,1)
                        q.call("cont");time.sleep(.03);q.call("stop")
                        check("native I2C successful completion and RXRDY",readw(0xec12)&0xf,6)
                        check("native I2C repeated-start D0950 ID",readw(0xec16)&0xff,0x91)
                        writew(0xec12,0);writew(0xec80,0x166);writew(0xec14,0);writew(0xec12,1)
                        q.call("cont");time.sleep(.03);q.call("stop")
                        check("native I2C unknown slave NACK",readw(0xec12)&0xf,0xa)
                        writew(0xec10,0x0780)
                        check("native I2C reset clears status",readw(0xec12)&0xf,0)
                    else:
                        # Original C60 firmware programs XBUS window3 at EC00.
                        writew(0xf01a,0x0ec1);writew(0xf11a,0x14bf)
                        writew(0xec80,0x162);writew(0xec82,3);writew(0xec84,0x32)
                        writew(0xec14,2);writew(0xec12,1)
                        check("TWI busy before transaction",readw(0xec12)&1,1)
                        q.call("cont");time.sleep(.02);q.call("stop")
                        check("TWI successful completion",readw(0xec12)&0xb,2)
                        writew(0xec12,0);writew(0xec80,0x162);writew(0xec82,3)
                        writew(0xec84,0x163);writew(0xec14,2);writew(0xec12,1)
                        q.call("cont");time.sleep(.02);q.call("stop")
                        check("TWI repeated-start read via DATA",readw(0xec16),0x32)
                        check("TWI repeats complete",readw(0xec12)&0xb,2)
                        writew(0xec12,0);writew(0xec80,0x166);writew(0xec14,1);writew(0xec12,1)
                        q.call("cont");time.sleep(.02);q.call("stop")
                        check("TWI unknown slave NACK",readw(0xec12)&0xb,0xa)
                    path=keypad_path(q)
                    check("C60 idle keyboard pullups",readw(0xef1a),0xf)
                    q.call("qom-set",{"path":path,"property":"power-key","value":True})
                    check("C60 red KB7 held",readw(0xef1a),0xd)
                    writew(0xef1a,0)
                    check("key input read only",readw(0xef1a),0xd)
                    q.call("qom-set",{"path":path,"property":"power-key","value":False})
                    check("C60 red KB7 released",readw(0xef1a),0xf)
                    writew(0xef1c,0x123f)
                    check("C60 six key outputs",readw(0xef1c),0x3f)
                    # CAPCOM1 real counter reload and ITC pending request, IE disabled.
                    writew(0xff50,0);writew(0xff9c,0);writew(0xff9e,0)
                    writew(0xfe54,0xf000);writew(0xfe50,0xf000)
                    check("CAPCOM1 T0REL latch",readw(0xfe54),0xf000)
                    check("CAPCOM1 T0 initial count",readw(0xfe50),0xf000)
                    writew(0xfe56,0xf800);writew(0xfe52,0xf800)
                    check("CAPCOM1 T1REL latch",readw(0xfe56),0xf800)
                    writew(0xff50,0x4040)
                    q.call("cont");time.sleep(.025);q.call("stop")
                    check("CAPCOM1 T0 overflow ITC32 pending",readw(0xff9c)&0x80,0x80)
                    check("CAPCOM1 T1 overflow ITC33 pending",readw(0xff9e)&0x80,0x80)
                    count0,count1=readw(0xfe50),readw(0xfe52)
                    report["checks"]["CAPCOM1 T0 reload range"]={"actual":hex(count0),"pass":count0>=0xf000}
                    report["checks"]["CAPCOM1 T1 reload range"]={"actual":hex(count1),"pass":count1>=0xf800}
                    writew(0xff50,0)
                    hold=readw(0xfe50)
                    q.call("cont");time.sleep(.025);q.call("stop")
                    check("CAPCOM1 stopped T0 unchanged",readw(0xfe50),hold)
                    report["pass"]=all(x["pass"] for x in report["checks"].values())
                    q.call("quit")
            except Exception as e:report["error"]=repr(e)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                log.seek(0);report["log_tail"]=log.read()[-1200:].decode(errors="replace")
    return report
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--report",type=pathlib.Path,required=True)
    p.add_argument("--native-i2c",action="store_true");a=p.parse_args();r=verify(a.qemu,a.board,a.native_i2c);s=json.dumps(r,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert r.get("pass"),"hardware SRAM overlay regression test failed"
