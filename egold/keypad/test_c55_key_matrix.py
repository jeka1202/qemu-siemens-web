#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic native C55 physical keyboard matrix checks, no handset firmware."""
import argparse,json,os,pathlib,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
sys.path.insert(0,str(root/"diagnostics"))
from c60_identity_boot import keypad_path

def run(binary,board):
    contacts={"left":(4,0),"up":(3,0),"down":(2,0),"right":(5,0),"send":(0,3),
              "0":(5,2),"1":(4,3),"2":(4,2),"3":(4,1),"4":(3,3),
              "5":(3,2),"6":(3,1),"7":(2,3),"8":(2,2),"9":(2,1),
              "star":(5,3),"hash":(5,1)}
    report={}
    with tempfile.TemporaryDirectory() as tmp:
        d=pathlib.Path(tmp);cfg=d/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        flash=d/"synthetic.bin";flash.write_bytes(b"\xff"*(8*1024*1024))
        qp,tp=port(),port()
        while qp==tp:tp=port()
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-accel","qtest","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null"]
        with (d/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    t("writew 0xf014 0x0ef0");t("writew 0xf114 0x048f")
                    def get():return int(t("readw 0xef1a").split()[1],16)
                    def row(mask):t(f"writew 0xef1c 0x{mask:x}")
                    assert int(t("readw 0xef18").split()[1],16)==0xa801
                    path=keypad_path(q)
                    def setprop(prop,value):q.call("qom-set",{"path":path,"property":prop,"value":value})
                    row(0)
                    setprop("c55-key-1",True)
                    report["legacy_default_unchanged"]=get()==0xf
                    setprop("power-key",True)
                    report["legacy_power_key"]=get()==0xd
                    setprop("power-key",False);setprop("c55-key-1",False)
                    setprop("c55-matrix",True)
                    passed=0
                    for key,(r,c) in contacts.items():
                        prop="c55-key-"+key
                        row(0x3f);setprop(prop,True)
                        assert get()==0xf, (key,"all rows high")
                        row(0x3f&~(1<<r))
                        assert get()==(0xf&~(1<<c)),(key,"matching row")
                        if r!=1:
                            row(0x3f&~(1<<1))
                            assert get()==0xf,(key,"unused row")
                        row(0);assert get()==(0xf&~(1<<c)),(key,"all rows low")
                        setprop(prop,False);assert get()==0xf,(key,"release")
                        passed+=1
                    report["all_17_contacts"]=passed==17
                    row(0x3f&~(1<<4))
                    setprop("c55-key-left",True);setprop("c55-key-1",True)
                    report["two_contacts_same_row"]=get()==0x6
                    setprop("c55-key-left",False);setprop("c55-key-1",False)
                    row(0x3f);setprop("power-key",True)
                    report["direct_power_independent_of_rows"]=get()==0xd
                    setprop("power-key",False);report["release_power"]=get()==0xf
                    setprop("c55-matrix",False);row(0);report["disable_restores_legacy"]=get()==0xf
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    print(json.dumps(report,indent=2));assert all(report.values())
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
