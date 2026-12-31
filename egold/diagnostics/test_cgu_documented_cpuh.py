#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check CPUH selection and preservation of oscillator/unknown divider paths."""
import argparse,json,os,re,subprocess,tempfile
from pathlib import Path
from test_itc_physical import QMP,connect_tcp,port,qtest

def run(binary,board,documented):
    ps=set()
    while len(ps)<2:ps.add(port())
    qp,tp=ps
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-accel","qtest","-display","none","-monitor","none","-serial","none","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-qtest-log","NUL" if os.name=="nt" else "/dev/null"]
    out={}
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);category_log=root/"clock-categories.log"
        env=os.environ.copy();env["EGOLD_CGU_DOCUMENTED_CPUH"]=str(int(documented));env["EGOLD_CGU_CPUH_OBSERVE"]="1"
        cases=[0,0x40,0x41,3,0x43,0x143,0x8043,0x243]
        with (root/"host.log").open("w+b") as log:
            proc=subprocess.Popen(cmd+["-d","guest_errors","-D",str(category_log)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    t("writew 0xf014 0x0ef0");t("writew 0xf114 0x14bf")
                    out["register_readback"]=True
                    for value in cases:
                        t(f"writew 0xefd0 {value:#x}")
                        out["register_readback"] &= int(t("readw 0xefd0").split()[1],16)==value
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        seen=set()
        if category_log.is_file():
            for line in category_log.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-cgu-doc-cpuh ns=-?\d+ pll_up=([01]) connected=([01]) cpuh=([01]) input26=([01]) divider=([012]) eligible=([01]) documented=([01]) hz=(\d+)",line)
                if m:seen.add(tuple(map(int,m.groups())))
        expected=set()
        for value in cases:
            pll=int(bool(value&1));connected=int(value&3==3);cpuh=int(bool(value&0x40))
            input26=int(not value&0x8000);div=min(2,(value>>8)&7)
            eligible=int(bool(connected and cpuh and input26 and div<=1))
            hz=(52000000 if documented and eligible else 26000000)//(2 if div else 1)
            expected.add((pll,connected,cpuh,input26,div,eligible,int(documented),hz))
        print("Synthetic CPUH classes:",json.dumps(sorted(seen)))
        out["exact_cpuh_clock_classes"]=expected.issubset(seen) and all(row[6]==int(documented) for row in seen)
    print(json.dumps(out,indent=2))
    assert all(out.values()),"Documented CPUH clock fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);p.add_argument("board",type=Path);a=p.parse_args()
    for flag in (False,True):run(a.qemu,a.board,flag)
