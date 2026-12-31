#!/usr/bin/env python3
"""Synthetic only: exercise fixed P7 bit-branch category helper only."""
import argparse,pathlib,sys,subprocess,tempfile,os,json,re
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board):
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0020, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..20]" = "A[1..21]", A21 = "GND", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        flash=root/"synthetic.bin";flash.write_bytes(b"\xff"*(8*1024*1024))
        ports=set()
        while len(ports)<3:ports.add(port())
        qp,tp,gp=ports
        logpath=root/"category.log"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-S","-icount","shift=0,align=off,sleep=off","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
             "-d","guest_errors","-D",str(logpath)]
        env=dict(os.environ,EGOLD_C55_BOARD_OBSERVE="1")
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    t("writew 0xff0c 0xc480")
                    # Two synthetic zero-displacement conditional bit branches.
                    # P7 short SFR selector E8 and explicit pins 5 and 7.
                    for addr,word in ((0xf300,0xe88a),(0xf302,0x5000),
                                      (0xf304,0xe89a),(0xf306,0x7000)):
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    assert rsp(gs,"P10="+(0xf300).to_bytes(4,"little").hex())=="OK"
                    rsp(gs,"s");rsp(gs,"s")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        observed=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-board-p7bit ns=(-?\d+) category=(\d+) count=(\d+)",line)
            if m:observed.append((int(m[2]),int(m[3])))
        result={"exact_p7_bit_branch_categories":observed==[(5,1),(7,1)]}
        print(json.dumps(result));assert all(result.values()),"Synthetic bit branch observer fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
