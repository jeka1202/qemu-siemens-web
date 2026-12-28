#!/usr/bin/env python3
"""Purely synthetic LV128ML SecSi address decoding regression; no firmware or device identity."""
import argparse,json,pathlib,subprocess,tempfile,time,sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP,connect_tcp,port
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from test_w30 import qtest

def run(binary,board,alias):
    result={'alias_enabled':alias}
    with tempfile.TemporaryDirectory() as d:
        root=pathlib.Path(d);cfg=root/"board.toml";flash=root/"synthetic.bin"
        pattern=bytes(range(256))
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200, c166-byte-writes = true, c166-secsi-read-alias = """+("true" if alias else "false")+""", otp1-data = \""""+pattern.hex()+"""\" }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..22]" = "A[1..23]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        image=bytearray(b"\xff"*0x1000000)
        for i,base in enumerate((0,0x400000,0x800000,0xc00000)):
            image[base+0x10:base+0x18]=bytes([0xa0+i])*8
        flash.write_bytes(image)
        qp,tp=port(),port()
        while tp==qp:tp=port()
        debug=root/"synthetic-debug.log"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-serial","none","-monitor","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
             "-debug-channels","log=cfi-flash,io=cfi-flash,time=on","-d","guest_errors","-D",str(debug)]
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                def wb(addr,val):t(f"writeb 0x{addr:x} 0x{val:x}")
                # Let the real mask ROM initialize the bus; no firmware runs.
                q.call("cont");time.sleep(.025);q.call("stop")
                result["buscon0"]=hex(rw(0xff0c));result["buscon1"]=hex(rw(0xff14))
                result["property_ok"]=q.call("qom-get",{"path":"/machine/peripheral/FLASH0","property":"otp1-data"})==pattern.hex()
                for base in (0,0x400000,0x800000,0xc00000):
                    row={"array":hex(rw(base+0x10))}
                    wb(base+0xaaa,0xaa);wb(base+0x555,0x55);wb(base+0xaaa,0x90)
                    row["manufacturer"]=hex(rw(base));row["device"]=hex(rw(base+2));wb(base,0xf0)
                    wb(base+0xaaa,0xaa);wb(base+0x555,0x55);wb(base+0xaaa,0x88)
                    row["secsi"]=[hex(rw(base+0x10+j)) for j in (0,2,4,6)]
                    wb(base+0xaaa,0xaa);wb(base+0x555,0x55);wb(base+0xaaa,0x90);wb(base,0)
                    row["after"]=hex(rw(base+0x10))
                    result[hex(base)]=row
                q.call("quit")
        finally:
            if p.poll() is None:p.terminate();p.wait(timeout=5)
            if debug.exists():
                result["flash_log"]=[x for x in debug.read_text(errors="replace").splitlines() if "FLASH0" in x][-150:]
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args()
    reports=[run(a.qemu,a.board,alias) for alias in (False,True)]
    print(json.dumps(reports,indent=2))
    expect=["0x1110","0x1312","0x1514","0x1716"]
    assert reports[0]["0x800000"]["secsi"]==["0xa2a2"]*4
    assert reports[1]["0x800000"]["secsi"]==expect
    for report in reports:
        for address,marker in (("0x400000","0xa1a1"),("0x800000","0xa2a2"),("0xc00000","0xa3a3")):
            row=report[address]
            assert row["array"]==row["after"]==marker
            assert row["manufacturer"]=="0x1" and row["device"]=="0x227e"
            if address!="0x800000":assert row["secsi"]==[marker]*4
        assert report["property_ok"]
