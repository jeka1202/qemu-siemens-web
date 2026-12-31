#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check the opt-in SCU constant observer on an erased synthetic board."""
import argparse,pathlib,sys,subprocess,tempfile,os,json,re
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest

def run(binary,board):
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..20]" = "A[1..21]", A21 = "GND", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        flash=root/"synthetic.bin";flash.write_bytes(b"\xff"*(8*1024*1024))
        qp,tp=port(),port()
        while qp==tp:tp=port()
        logpath=root/"category.log"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-accel","qtest","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
             "-d","guest_errors","-D",str(logpath)]
        env=dict(os.environ,EGOLD_C55_SCU_IDENT_OBSERVE="1")
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    regs=(0xf00e,0xf076,0xf07a,0xf07c,0xf07e,0xf074)
                    for a in regs:
                        t(f"readw 0x{a:x}")
                    t("readw 0xf07c")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        observed=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-scu-ident ns=(-?\d+) kind=(\d+) count=(\d+)",line)
            if m:observed.append((int(m[2]),int(m[3])))
        result={"exact_scu_ident_categories":observed==[(i,1) for i in range(6)]+[(3,2)]}
        print(json.dumps(result));assert result["exact_scu_ident_categories"],"SCU observer not reached by the intended synthetic bus reads"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
