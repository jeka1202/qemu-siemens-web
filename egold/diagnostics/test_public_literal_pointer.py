#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate actual pointer formation vs pointer increment in synthetic ordinary flash.
No original handset input or raw result values.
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
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_POINTER"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset)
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
                    t("writew 0xf300 0xf5e6") # MOV R5,#1
                    t("writew 0xf302 0x0001")
                    t("writew 0xf304 0xf7e6") # MOV R7,#offset-1
                    t(f"writew 0xf306 0x{offset-1:x}")
                    t("writew 0xf308 0x7500") # ADD R7,R5
                    t("writew 0xf30a 0x57f0") # MOV R5,R7
                    t("writew 0xf30c 0x65f0") # MOV R6,R5
                    for n in range(7):
                        t(f"writew 0x{0xf30e+2*n:x} 0x4698") # MOV R4,[R6+]
                    reg(0x10,0xf300,4)
                    for _ in range(5):rsp(gs,"s")
                    got=[]
                    for _ in range(7):
                        rsp(gs,"s")
                        raw=bytes.fromhex(rsp(gs,"g"))
                        got.append(struct.unpack("<H",raw[8:10])[0])
                    out["word_reads_match"]=b"".join(x.to_bytes(2,"little") for x in got)==marker
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal ns=(-?\d+) group=([0123]) count=(\d+) coverage=(\d+)",line)
            if m:events.append(tuple(map(int,m.groups())))
        out["ordinary_literal_coverage"]=bool(events) and max(x[3] for x in events)==len(marker)
        out["mapped_reads_matched"]=sum(1 for x in events if x[1] in (2,3))==7 and all(x[1] in (2,3) for x in events)
        pointers=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-pointer ns=(-?\d+) form=(\d+) ext=(\d+) writer_seen=([01]) writer=(\d+) gap=(\d+) writer_sites=(\d+) same_nesting=([01])",line)
            if m:pointers.append(tuple(map(int,m.groups())))
        out["reader_postincrement"]=len(pointers)==7 and all(x[1]==5 and x[3]==1 for x in pointers)
        out["initial_writer_copy"]=len(pointers)==7 and pointers[0][4]==2 and pointers[0][5]==1
        out["later_writers_pointer_step"]=len(pointers)==7 and all(x[4]==11 and x[5]==1 and x[7]==1 for x in pointers[1:])
        origins=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-origin ns=(-?\d+) seen=([01]) kind=(\d+) gap=(\d+) increments=(\d+) same_nesting=([01])",line)
            if m:origins.append(tuple(map(int,m.groups())))
        out["semantic_origin_survives_increments"]=len(origins)==7 and all(
            row[1]==1 and row[2]==2 and row[3]==i+1 and row[4]==i and row[5]==1
            for i,row in enumerate(origins))
        lineage=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-lineage ns=(-?\d+) root=([01]) kind=(\d+) gap=(\d+) copies=(\d+) increments=(\d+) same_nesting=([01])",line)
            if m:lineage.append(tuple(map(int,m.groups())))
        out["full_word_copy_lineage_survives_increments"]=len(lineage)==7 and all(
            row[1]==1 and row[2]==8 and row[3]==i+3 and row[4]==2 and row[5]==i and row[6]==1
            for i,row in enumerate(lineage))
        alu=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-alu ns=(-?\d+) op=(\d+) form=(\d+) left=(\d+) right=(\d+)",line)
            if m:alu.append(tuple(map(int,m.groups())))
        out["arithmetic_pointer_formation"]=len(alu)==7 and all(row[1:]==(1,2,1,1) for row in alu)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Literal observer fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
