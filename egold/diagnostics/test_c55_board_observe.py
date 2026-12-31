#!/usr/bin/env python3
"""Synthetic only: exercise fixed public port/keypad access categories."""
import argparse,pathlib,sys,subprocess,tempfile,os,json,re
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import keypad_path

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
        env=dict(os.environ,EGOLD_C55_BOARD_OBSERVE="1")
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    for a in (0xffc4,0xffc8,0xffcc,0xffd0,0xffd4,0xffd2,0xffd6):
                        t(f"readw 0x{a:x}")
                    t("writew 0xffd0 0")
                    t("writew 0xffd2 0")
                    # The PMB7850 XBUS window resets disabled. Map public 256-byte
                    # window zero at EF00 before testing its keypad MMIO.
                    t("writew 0xf014 0x0ef0")
                    t("writew 0xf114 0x048f")
                    assert int(t("readw 0xef18").split()[1],16)==0xa801, "Synthetic XBUS keypad ID not mapped"
                    path=keypad_path(q)
                    for held in (True,False):
                        q.call("qom-set",{"path":path,"property":"power-key","value":held})
                        value=int(t("readw 0xef1a").split()[1],16)
                        assert value==(0xd if held else 0xf), f"Synthetic keypad held={held}: {value:#x}"
                    t("readw 0xef1c")
                    for value in (0,0x3f,0x20):
                        t(f"writew 0xef1c 0x{value:x}")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        observed={"port":[],"keypad":[]}
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-board-(port|keypad) ns=(-?\d+) category=(\d+) count=(\d+)",line)
            if m:observed[m[1]].append((int(m[3]),int(m[4])))
        result={"exact_port_categories":observed["port"]==[(i,1) for i in range(9)],
                "exact_keypad_categories":observed["keypad"]==[(i,1) for i in range(6)]}
        print(json.dumps(result));assert all(result.values()),"Board access observer fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
