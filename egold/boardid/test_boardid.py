#!/usr/bin/env python3
"""Verify C60 board ID pulls plus the previous PMB7850 core/memory tests."""
import argparse,json,pathlib,subprocess,sys,tempfile
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"))
sys.path.insert(0,str(base/"nor"))
sys.path.insert(0,str(base/"boot"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def verify(binary,board,split_exi=False,native_exi=False):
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
                    p713=0x2000 if "P7_13 = 1" in board.read_text() else 0
                    check("P7.13 physical input level",readw(0xffd0)&0x2000,p713)
                    writew(0xffd0,0);writew(0xffd2,0x2000)
                    check("P7.13 driven low overrides input",readw(0xffd0)&0x2000,0)
                    writew(0xffd0,0x2000)
                    check("P7.13 driven high",readw(0xffd0)&0x2000,0x2000)
                    writew(0xffd2,0);writew(0xffd0,0)
                    released_p713=readw(0xffd0)&0x2000
                    if "P7_13 = 1" in board.read_text() or "P7_13 = 0" in board.read_text():
                        check("P7.13 release restores driven board input",released_p713,p713)
                    else:
                        # No external source is attached: floating pad release is not a defined logic level.
                        report["floating_p7_13_after_release"]=hex(released_p713)

                    # P6 uses the actual existing port latch and direction registers,
                    # not a fake status. No external camera/pad mapping is assumed.
                    check("DP6 reset",readw(0xffce),0)
                    writew(0xffce,0x001f)
                    writew(0xffcc,0x0015)
                    check("DP6 direction retained",readw(0xffce)&0x1f,0x1f)
                    check("P6 output latch",readw(0xffcc)&0x1f,0x15)
                    writew(0xffcc,0x000a)
                    check("P6 output changes",readw(0xffcc)&0x1f,0x0a)
                    writew(0xffce,0)
                    check("P6 direction cleared",readw(0xffce)&0x1f,0)
                    if "P6_12 = 1" in board.read_text() and "P6_13 = 1" in board.read_text():
                        check("P6 high input levels when released",readw(0xffcc)&0x3000,0x3000)
                        writew(0xffcc,0);writew(0xffce,0x3000)
                        check("P6 driven low overrides board input levels",readw(0xffcc)&0x3000,0)
                        writew(0xffce,0)
                        check("P6 released inputs recover high levels",readw(0xffcc)&0x3000,0x3000)
                    # SCU edge inputs in an isolated synthetic test, no guest firmware.
                    todo=["/machine"];scu=None
                    while todo and not scu:
                        parent=todo.pop(0)
                        for entry in q.call("qom-list",{"path":parent}):
                            kind=entry.get("type","")
                            if not kind.startswith("child<"):continue
                            child=parent+"/"+entry["name"]
                            if kind=="child<c166-scu>":scu=child;break
                            todo.append(child)
                    assert scu,"SCU QOM object unavailable"
                    def exi(n,v):
                        # The native upstream exposes separate A/B pins; the
                        # older backport additionally has a combined EXI adapter.
                        pin,idx=((f"EXA{n}",0) if n<8 else ("EXB",n-8)) if native_exi else ((("EXA",n) if n<8 else ("EXB",n-8)) if split_exi else ("EXI",n))
                        t(f"set_irq_in {scu} {pin} {idx} {v}")
                    def irq6():return readw(0xff94)&0x80
                    check("EXICON reset",readw(0xf1c0),0)
                    check("EXISEL reset",readw(0xf1da),0)
                    writew(0xff94,0);writew(0xf1c0,0x1000)
                    check("EXICON rising-edge readback",readw(0xf1c0),0x1000)
                    check("no EXI6 request without input",irq6(),0)
                    exi(6,1)
                    check("EXI6 A rising generates IC30 pending",irq6(),0x80)
                    writew(0xff94,0);exi(6,1);exi(6,0)
                    check("same level and reverse edge ignored",irq6(),0)
                    writew(0xf1c0,0x2000);exi(6,1)
                    check("falling mode ignores rising edge",irq6(),0)
                    exi(6,0);check("EXI6 falling edge",irq6(),0x80)
                    writew(0xff94,0);writew(0xf1da,0x1000);writew(0xf1c0,0x3000)
                    check("EXISEL B readback",readw(0xf1da),0x1000)
                    exi(6,1);check("B selection ignores A",irq6(),0)
                    exi(14,1);check("B rising edge",irq6(),0x80)
                    writew(0xff94,0);exi(14,0);check("B falling edge",irq6(),0x80)
                    writew(0xff94,0);writew(0xf1c0,0);exi(14,1)
                    check("disabled EXI6 no interrupt",irq6(),0)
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
    p.add_argument("--split-exi",action="store_true");p.add_argument("--native-exi",action="store_true");a=p.parse_args();r=verify(a.qemu,a.board,a.split_exi,a.native_exi);s=json.dumps(r,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert r.get("pass"),"hardware SRAM overlay regression test failed"
