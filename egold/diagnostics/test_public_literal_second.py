#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify exact fixed-literal memory copy and later RAM reads in synthetic fixture.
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
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_POINTER"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset);env["EGOLD_LITERAL_DESTINATION"]="1"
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
                    pc=0xf300
                    def emit(w):
                        nonlocal pc
                        t(f"writew 0x{pc:x} 0x{w:x}")
                        pc+=2
                    emit(0xf4e6);emit(0xf380) # MOV R4,#dest
                    for n in range(7):
                        emit(0xf6e6);emit(offset+2*n)
                        emit(0x46d8) # MOV [R4+],[R6]
                    emit(0xf4e6);emit(0xf3a0) # second destination
                    for n in range(7):
                        emit(0xf6e6);emit(0xf380+2*n)
                        emit(0x46d8) # MOV [R4+],[R6]
                    emit(0xf5e6);emit(0xf3a0) # MOV R5,#second
                    for _ in range(7):emit(0x3598) # MOV R3,[R5+]
                    reg(0x10,0xf300,4)
                    for _ in range(31):rsp(gs,"s")
                    got=[]
                    for _ in range(7):
                        rsp(gs,"s")
                        raw=bytes.fromhex(rsp(gs,"g"))
                        got.append(struct.unpack("<H",raw[6:8])[0])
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
        trail=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-destination ns=(-?\d+) event=(\d+) stores=(\d+) reads=(\d+) other=(\d+) written=(\d+) consumed=(\d+) current=(\d+) contiguous=([01]) gap=(\d+)",line)
            if m:trail.append(tuple(map(int,m.groups())))
        stores=[x for x in trail if x[1]==1]
        reads=[x for x in trail if x[1]==2]
        out["exact_destination_copy"]=len(stores)==7 and stores[-1][2]==7 and stores[-1][5]==14 and stores[-1][7:9]==(14,1)
        out["exact_destination_readback"]=len(reads)==7 and reads[-1][3]==7 and reads[-1][6]==14 and reads[-1][9]>0
        out["no_nonram_destination"]=not any(x[1]==3 for x in trail)
        consumers=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-consumer ns=(-?\d+) class=(\d+) form=(\d+) sites=(\d+) relation=(\d+)",line)
            if m:consumers.append(tuple(map(int,m.groups())))
        out["consumer_instruction_class"]=len(consumers)==7 and all(row[1:]==(2,7,i+1,0) for i,row in enumerate(consumers))
        second=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-second ns=(-?\d+) event=(\d+) stores=(\d+) reads=(\d+) other=(\d+) written=(\d+) consumed=(\d+) current=(\d+) contiguous=([01]) gap=(\d+) class=(\d+) form=(\d+) sites=(\d+)",line)
            if m:second.append(tuple(map(int,m.groups())))
        stores2=[x for x in second if x[1]==1]
        reads2=[x for x in second if x[1]==2]
        out["second_contiguous_copy"]=len(stores2)==7 and stores2[-1][2]==7 and stores2[-1][5]==14 and stores2[-1][7:9]==(14,1)
        out["second_readback"]=len(reads2)==7 and reads2[-1][3]==7 and reads2[-1][6]==14 and all(x[10:]==(1,5,i+1) for i,x in enumerate(reads2))
        out["second_no_nonram"]=not any(x[1]==3 for x in second)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Literal destination fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
