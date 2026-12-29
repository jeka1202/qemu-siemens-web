#!/usr/bin/env python3
"""Synthetic PCF8812 SSC/LCD integration test. This is not a firmware boot screenshot."""
import argparse,json,os,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"));sys.path.insert(0,str(base/"nor"));sys.path.insert(0,str(base/"boot"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp
sys.path.insert(0,str(base/"diagnostics"))
from mmio_diff import summarize_pcf8812

def verify(binary,board,half_duplex_tx=False,rs_p76=False,native_supply=False):
    report={"synthetic":True,"menu_verified":False,"half_duplex_tx_hypothesis":half_duplex_tx,"rs_p76_hypothesis":rs_p76,"native_supply":native_supply,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL"]
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        debug=root/"pcf-debug.log"
        cmd += ["-d","guest_errors","-D",str(debug)]
        with (root/"qemu.log").open("w+b") as log:
            env=os.environ.copy();env.pop("EGOLD_SSC_HALF_DUPLEX_TX",None)
            if half_duplex_tx:env["EGOLD_SSC_HALF_DUPLEX_TX"]="1"
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent,env=env)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def check(name,actual,expected):report["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
                    def bit(a,i,val):
                        v=rw(a);ww(a,(v|(1<<i)) if val else (v&~(1<<i)))
                    def run():
                        q.call("cont");time.sleep(.008);q.call("stop")
                    # Isolate the synthetic test in real core IRAM.
                    assert rsp(gs,"P21=8016")=="OK"
                    ww(0xf300,0xff0d)
                    assert rsp(gs,"P10=00f30000")=="OK"
                    # Firmware-detected Epson pull inputs.
                    check("P7.5 pull high",rw(0xffd0)&0x20,0x20)
                    check("P7.7 pull high",rw(0xffd0)&0x80,0x80)
                    bit(0xffc4,11,True);bit(0xffc6,11,True)
                    rs,rs_dir,rs_bit=(0xffd0,0xffd2,6) if rs_p76 else (0xffd4,0xffd6,13)
                    bit(rs,rs_bit,False);bit(rs_dir,rs_bit,True)
                    bit(0xffc8,2,False);bit(0xffca,2,True);run()
                    bit(0xffc8,2,True);run()
                    # Original FW control value 4037, then EN bit.
                    lb=0x80 if half_duplex_tx else 0
                    ww(0xffb2,0x4037|lb);ww(0xf0b4,0);ww(0xffb2,0xc037|lb)
                    echo_ok=True
                    bit(0xffc4,11,False)
                    def send(v,dc):
                        nonlocal echo_ok
                        bit(rs,rs_bit,dc)
                        ww(0xf0b0,v)
                        if not (rw(0xffb2)&0x1000):raise RuntimeError("SSC not busy after TB write")
                        run()
                        if rw(0xffb2)&0x1000:raise RuntimeError("SSC stuck busy")
                        if half_duplex_tx:echo_ok &= rw(0xf0b2)==v
                    def command(c,data=()):
                        send(c,False)
                        for b in data:send(b,True)
                    def frame(name):
                        file=root/(name+".ppm")
                        q.call("screendump",{"filename":str(file),"format":"ppm"})
                        raw=file.read_bytes()
                        # QEMU PPM P6 header contains no comments normally.
                        parts=raw.split(b"\n",3)
                        assert parts[0]==b"P6"
                        w,h=map(int,parts[1].split());assert parts[2]==b"255"
                        pixels=parts[3]
                        assert len(pixels)==w*h*3,(len(pixels),w,h)
                        return w,h,pixels
                    def sample(pixels,w,x,y):
                        offset=(w*y+x)*3
                        return list(pixels[offset:offset+3])
                    OFF=[255,255,255];ON=[0,0,0]
                    command(0x20) # active, horizontal, basic instructions
                    command(0x0c) # normal
                    command(0x80);command(0x40)
                    send(0x80,True);send(0x40,True);send(0x01,True)
                    w,h,pixels=frame("normal")
                    check("visible C55 panel dimensions",[w,h],[101,64])
                    if [w,h]!=[101,64]:raise RuntimeError("LCD native surface not realized")
                    check("normal page MSB at top",sample(pixels,w,0,0),ON)
                    check("normal page D6 on second row",sample(pixels,w,1,1),ON)
                    check("normal adjacent zero",sample(pixels,w,1,0),OFF)
                    check("normal page LSB at bottom",sample(pixels,w,2,7),ON)
                    check("normal LSB does not light top",sample(pixels,w,2,0),OFF)
                    command(0x0d)
                    w,h,pixels=frame("inverse")
                    check("inverse first bit",sample(pixels,w,0,0),OFF)
                    check("inverse zero bit",sample(pixels,w,1,0),ON)
                    command(0x09)
                    w,h,pixels=frame("all-on")
                    check("all segments on",set(pixels)=={0},True)
                    command(0x08)
                    w,h,pixels=frame("blank")
                    check("display blank",set(pixels)=={255},True)
                    command(0x0c)
                    command(0x80|101);command(0x40)
                    send(0x80,True);send(0x80,True)
                    w,h,pixels=frame("horizontal-wrap")
                    check("horizontal wrap to next page",sample(pixels,w,0,8),ON)
                    check("horizontal wrap leaves adjacent column clear",sample(pixels,w,1,8),OFF)
                    command(0x22) # vertical addressing
                    command(0x80|2);command(0x48)
                    send(0x01,True);send(0x80,True)
                    w,h,pixels=frame("vertical-wrap")
                    check("vertical page8 wraps to next column",sample(pixels,w,3,0),ON)
                    check("vertical wrap leaves adjacent bit clear",sample(pixels,w,3,1),OFF)
                    bit(0xffc8,2,False);run()
                    bit(0xffc8,2,True);run()
                    command(0x20);command(0x0c)
                    w,h,pixels=frame("ram-retained")
                    check("reset preserves DDRAM",sample(pixels,w,0,0),ON)
                    check("reset preserves later page",sample(pixels,w,0,8),ON)
                    check("reset preserves zero bits",sample(pixels,w,1,0),OFF)
                    # Negative route control: data while CS is deasserted
                    # must not modify the previously verified frame.
                    bit(0xffc4,11,True)
                    send(0xff,True)
                    _,_,after=frame("deselected")
                    check("deselected transfer preserves visible frame",after==pixels,True)
                    if native_supply:
                        # The powered board fixture must obey upstream
                        # power input gating: no guest firmware involved.
                        vdd="/machine/peripheral/LCD_VDDIO"
                        vci="/machine/peripheral/LCD_VCI"
                        check("nominal VDDIO rail",q.call("qom-get",{"path":vdd,"property":"voltage"}),2900)
                        check("nominal VCI rail",q.call("qom-get",{"path":vci,"property":"voltage"}),2650)
                        q.call("qom-set",{"path":vci,"property":"voltage","value":0})
                        bit(0xffc4,11,False)
                        _,_,off_before=frame("power-off")
                        send(0xff,True)
                        _,_,off_after=frame("power-off-after-transfer")
                        check("unpowered LCD ignores transfer",off_after==off_before,True)
                        q.call("qom-set",{"path":vci,"property":"voltage","value":2650})
                        bit(0xffc8,2,False);run();bit(0xffc8,2,True);run()
                        command(0x20);command(0x0c);command(0x80);command(0x40)
                        send(0x80,True)
                        w,h,pixels=frame("power-restored")
                        check("powered LCD resumes actual writes",sample(pixels,w,0,0),ON)
                    if half_duplex_tx:check("half duplex RX echo on transmitted bytes",echo_ok,True)
                    report["pass"]=all(x["pass"] for x in report["checks"].values())
                    q.call("quit")
            except Exception as e:report["error"]=repr(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                log.seek(0);report["log_tail"]=log.read()[-3000:].decode(errors="replace")
                if "pass" in report:
                    with debug.open("r",encoding="utf-8",errors="replace") as stream:
                        report["pcf8812_ddram"]=summarize_pcf8812(stream)
                    routes=report["pcf8812_ddram"]["routing"]
                    check("selected command counter",routes["selected_command_words"]>0,True)
                    check("selected data counter",routes["selected_data_words"]>0,True)
                    check("accepted DDRAM counter",report["pcf8812_ddram"]["accepted_bytes_observed"]>0,True)
                    report["pass"]=all(x["pass"] for x in report["checks"].values())
    return report
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("qemu",type=pathlib.Path);ap.add_argument("board",type=pathlib.Path)
    ap.add_argument("--report",type=pathlib.Path,required=True);ap.add_argument("--half-duplex-tx",action="store_true");ap.add_argument("--rs-p76",action="store_true");ap.add_argument("--native-supply",action="store_true");a=ap.parse_args()
    r=verify(a.qemu,a.board,a.half_duplex_tx,a.rs_p76,a.native_supply);out=json.dumps(r,indent=2);print(out);a.report.write_text(out+"\n")
    assert r.get("pass"),"PCF8812 synthetic SSC/LCD test failed"
