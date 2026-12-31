#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify same routine runs twice, first returns without fixed literal, second reads it.
Only differential aggregate emitted; no original handset firmware.
"""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board):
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
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset);env["EGOLD_LITERAL_POINTER"]="1";env["EGOLD_LITERAL_BRANCH"]="1";env["EGOLD_LITERAL_INVOCATION_DIFF"]="1"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-monitor","none","-serial","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=0,align=off,sleep=off",
             "-d","guest_errors","-D",str(logpath)]
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def reg(n,v,size=2):
                        if rsp(gs,f"P{n:x}="+v.to_bytes(size,"little").hex())!="OK":raise RuntimeError("register setup")
                    t("writew 0xff0c 0xc480")
                    # Ordinary reads ensure mapped flash is in normal array mode.
                    for _ in range(64):t("readw 0x800100")
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x12,0x200)
                    reg(0x1b,0xf800);reg(0x1c,0xfd00);reg(6,offset)
                    # A completed no-literal invocation (CMP NE skips read),
                    # then the same routine with equal input reads the fixed marker.
                    words=(0x00cc,0x00cc,0xf4e6,0,0x00ca,0xf340,
                           0xf4e6,1,0x00ca,0xf340,0x00cc)
                    for i,word in enumerate(words):
                        t(f"writew {0xf300+2*i:#x} {word:#x}")
                    for i,word in enumerate((0x4148,0x023d,0xf4f2,offset,0x00cb)):
                        t(f"writew {0xf340+2*i:#x} {word:#x}")
                    reg(0x10,0xf300,4)
                    if rsp(gs,"Z0,f314,2")!="OK":raise RuntimeError("breakpoint")
                    rsp(gs,"c")
                    raw=bytes.fromhex(rsp(gs,"g"))
                    out["both_calls_return"]=struct.unpack("<I",raw[32:36])[0]==0xf314
                    out["second_invocation_reads_marker"]=struct.unpack("<H",raw[8:10])[0]==int.from_bytes(marker[:2],"little")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-literal-invocation-diff ns=-?\d+ rank=(\d+) complete_same=(\d+) diverged=(\d+) prefix=(\d+) mask=(\d+) current_count=(\d+) current_truncated=([01]) prior_truncated=([01])",line)
            if m:events.append(tuple(map(int,m.groups())))
        out["completed_invocation_different_branch"]=events==[(1,1,1,0,0,1,0,0)]
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Literal invocation differential fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
