#!/usr/bin/env python3
"""Synthetic SSC/LCD integration test. This is not a firmware boot screenshot."""
import argparse,json,pathlib,subprocess,sys,tempfile,time
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"));sys.path.insert(0,str(base/"nor"));sys.path.insert(0,str(base/"boot"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from probe_c60_fullflash import rsp

def verify(binary,board):
    report={"synthetic":True,"menu_verified":False,"checks":{}}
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
        with (root/"qemu.log").open("w+b") as log:
            p=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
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
                    bit(0xffd4,13,False);bit(0xffd6,13,True)
                    bit(0xffc8,2,False);bit(0xffca,2,True);run()
                    bit(0xffc8,2,True);run()
                    # Original FW control value 4037, then EN bit.
                    ww(0xffb2,0x4037);ww(0xf0b4,0);ww(0xffb2,0xc037)
                    bit(0xffc4,11,False)
                    def send(v,dc):
                        bit(0xffd4,13,dc)
                        ww(0xf0b0,v)
                        if not (rw(0xffb2)&0x1000):raise RuntimeError("SSC not busy after TB write")
                        run()
                        if rw(0xffb2)&0x1000:raise RuntimeError("SSC stuck busy")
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
                    command(0x11)
                    command(0x2a,(0,3));command(0x2b,(0,0))
                    command(0x3a,(3,));command(0x2c,(0xf0,0x00,0xf0,0x00,0xff,0xff))
                    w,h,pixels=frame("blank")
                    check("panel dimensions",[w,h],[101,80])
                    check("display off is black",list(pixels[:12]),[0]*12)
                    command(0x29)
                    w,h,pixels=frame("packed")
                    check("packed RGB444 pixels",list(pixels[:12]),[255,0,0,0,255,0,0,0,255,255,255,255])
                    command(0x2d,tuple([0,2,4,6,8,10,12,15]*2+[0,5,10,15]))
                    command(0x3a,(2,));command(0x2a,(0,1));command(0x2b,(1,1))
                    command(0x2c,(0xe0,0x1c))
                    w,h,pixels=frame("palette")
                    check("indexed palette pixels",list(pixels[w*3:w*3+6]),[255,0,0,0,255,0])
                    # C60 FW27 actually switches SSC from 0xC037 (8-bit)
                    # to 0xC03B (12-bit MSB-first) for RGB444 RAM writes.
                    command(0x3a,(3,));command(0x2a,(0,2));command(0x2b,(2,2))
                    command(0x2c)
                    ww(0xffb2,0x403b);ww(0xffb2,0xc03b)
                    for rgb in (0xf00,0x0f0,0x00f):send(rgb,True)
                    w,h,pixels=frame("framed12")
                    check("12-bit SSC three complete RGB444 pixels",list(pixels[2*w*3:2*w*3+9]),[255,0,0,0,255,0,0,0,255])
                    ww(0xffb2,0x4037);ww(0xffb2,0xc037)
                    command(0x2a,(3,3));command(0x2b,(2,2));command(0x2c,(0xff,0xf0))
                    w,h,pixels=frame("byte-after-framed12")
                    check("8-bit command/data after 12-bit SSC",list(pixels[(2*w+3)*3:(2*w+4)*3]),[255,255,255])
                    report["pass"]=all(x["pass"] for x in report["checks"].values())
                    q.call("quit")
            except Exception as e:report["error"]=repr(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                log.seek(0);report["log_tail"]=log.read()[-3000:].decode(errors="replace")
    return report
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("qemu",type=pathlib.Path);ap.add_argument("board",type=pathlib.Path)
    ap.add_argument("--report",type=pathlib.Path,required=True);a=ap.parse_args()
    r=verify(a.qemu,a.board);out=json.dumps(r,indent=2);print(out);a.report.write_text(out+"\n")
    assert r.get("pass"),"C60 synthetic SSC/LCD test failed"
