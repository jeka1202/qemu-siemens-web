#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent synthetic C166 division category fixture; no original image."""
import argparse,pathlib,sys,subprocess,tempfile,os,json,re
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml";config=board.read_text(encoding="utf-8")
        for before,after in (("size = 0x200000","size = 0x80000"),
            ('"A[0..19]" = "A[1..20]"','"A[0..17]" = "A[1..18]"'),('CS1 = "CS_SRAM"','CS2 = "CS_SRAM"')):
            if config.count(before)!=1:raise ValueError("fixture board layout changed")
            config=config.replace(before,after)
        cfg.write_text(config+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        image=b"\xff"*(8*1024*1024);flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps;logpath=root/"categories.log"
        env=os.environ.copy();env["EGOLD_DIVISION_OBSERVE"]="1"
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
                    reg(0x19,0xfc00);reg(0x1a,0xfb00)
                    cases=[(0x404b,0,10,2),(0x404b,0,0x8000,0xffff),
                           (0x405b,0,5,0),(0x406b,1,0,1),
                           (0x407b,1,0,1),(0x407b,0,10,2)]
                    for i,(opcode,hi,lo,divisor) in enumerate(cases):
                        pc=0xf300+2*i;t(f"writew 0x{pc:x} 0x{opcode:x}")
                        reg(0x17,hi);reg(0x18,lo);reg(4,divisor);reg(0x1d,0)
                        reg(0x10,pc,4);rsp(gs,"s")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-c166-division ns=(-?\d+) form=(\d+) category=(\d+) count=(\d+)",line)
            if m:events.append(tuple(map(int,m.groups()[1:])))
        out["exact_division_categories"]=events==[(1,0,1),(1,2,1),(2,1,1),(3,2,1),(4,2,1),(4,0,1)]
        out["unchanged_dummy"]=flash.read_bytes()==image
    print(json.dumps(out,indent=2));assert out and all(v is True for v in out.values()),"C166 division category fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
