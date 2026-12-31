#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify optional documented CS2 read clock calculation and executed word read."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def one(binary,board,enable):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        cfg=root/"board.toml";config=board.read_text(encoding="utf-8")
        for before,after in (
            ("size = 0x200000","size = 0x80000"),
            ('"A[0..19]" = "A[1..20]"','"A[0..17]" = "A[1..18]"'),
            ('CS1 = "CS_SRAM"','CS2 = "CS_SRAM"')):
            if config.count(before)!=1:raise ValueError("fixture board layout changed")
            config=config.replace(before,after)
        cfg.write_text(config+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        image=bytearray(b"\xff")*(8*1024*1024)
        marker=b"Wrong Software";offset=0x100
        image[offset:offset+len(marker)]=marker
        image[0x80:0x82]=b"\x02\x00"
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_EBU_CS2_READ_OBSERVE"]="1";env["EGOLD_EBU_CS2_READ_CYCLES"]=str(int(enable))
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-monitor","none","-serial","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}","-accel","tcg,thread=single,vcpu-timers=on",
             "-d","guest_errors","-D",str(logpath)]
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def reg(n,v,size=2):
                        if rsp(gs,f"P{n:x}="+v.to_bytes(size,"little").hex())!="OK":raise RuntimeError("register setup")
                    # CS2 external SRAM at 0x60000 (4KiB window); 16-bit
                    # demux, no READY, MTTC enabled; MCTC=13 → 2 wait clocks.
                    t("writew 0xfe1a 0x0600")
                    t("writew 0xff16 0x04ad")
                    t("writew 0x60000 0x1234")
                    out["external_synthetic_ram_mapping"]=int(t("readw 0x60000").split()[1],16)==0x1234
                    for addr,word in [(0xf300,0xf4f2),(0xf302,0x4000),(0xf304,0x00cc),(0xf306,0x00cc)]:
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    reg(0x19,0xfc00);reg(0x1a,0xfb00)
                    reg(0x1b,0xf800);reg(0x1c,0xfd00)
                    reg(0x13,0x18);reg(0x11,0)
                    reg(0x10,0xf300,4)
                    if rsp(gs,"Z0,f306,2")!="OK":raise RuntimeError("fixture breakpoint")
                    rsp(gs,"c")
                    raw=bytes.fromhex(rsp(gs,"g"))
                    out["executed_word_read"]=(struct.unpack("<I",raw[32:36])[0]==0xf306 and struct.unpack("<H",raw[8:10])[0]==0x1234)
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-ebu-cs2-read ns=(-?\d+) clocks=(\d+) charged=([01]) count=(\d+)",line)
            if m:events.append(tuple(map(int,m.groups()[1:])))
        out["exact_4_clock_selection_and_charge"]=(events==[(4,int(enable),1)])
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();out={str(int(enable)):one(a.qemu,a.board,enable) for enable in (False,True)}
    print(json.dumps(out,indent=2))
    assert all(all(v is True for v in case.values()) for case in out.values()),"CS2 read timing fixture failed"
