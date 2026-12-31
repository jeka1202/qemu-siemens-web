#!/usr/bin/env python3
"""Compare public physical C166 page/segment extension lifetime across JMPR.
CPU-only synthetic memory and instructions; original handset firmware not used.
"""
import argparse
import json
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "windows"))
sys.path.insert(0, str(root / "nor"))
from win_smoke import QMP, connect_tcp, port
from test_w30 import qtest
from c60_identity_boot import rsp

COND = ("cc_uc", "cc_net", "cc_z", "cc_nz", "cc_v", "cc_nv", "cc_n", "cc_nn",
        "cc_c", "cc_nc", "cc_sgt", "cc_sle", "cc_slt", "cc_sge", "cc_ugt", "cc_ule")

def reference(golden):
    text=golden.read_text(encoding="utf-8")
    if not re.search(r"ISA_GOLDEN_HASH 0xD624F291\b",text):
        raise ValueError("unexpected physical adjacent corpus revision")
    rows=[[int(w.strip(),0) for w in line.split(",")]
          for line in re.findall(r"^\s*\.word\s+([^\r\n]+)",text,re.M)]
    cases=[]
    # preceding groups: five jump forms x 240 PSW cases, then
    # 4 bit jumps x5 bits x18 variants = 1560. Capture first
    # JMPR/EXTP, EXTS and EXTSR cases, not ESFR hardware identity.
    for row_index,name,count in [
        (1560+3*(count-1)+offset,name,count)
        for count in range(1,5) for offset,name in [(0,"EXTP"),(1,"EXTS")]
    ]+[(1573,"EXTSR",4)]:
        row=rows[row_index]
        if row[0]*2+1!=len(row): raise ValueError("bad record")
        fields=dict(zip(row[1::2],row[2::2]))
        if fields.get(26)!=1 or not all(n in fields for n in range(10,15)):
            raise ValueError("wrong physical row selection")
        cases.append((name,count,[fields[n] for n in range(10,15)]))
    return cases

def run(binary, board, golden):
    cases = reference(golden)
    report = {"synthetic": True, "physical_reference": "C60 adjacent D624F291",
              "scope": "EXTP/EXTS/EXTSR lifetime across taken JMPR on C166S",
              "selected": len(cases), "executed": 0, "failed": 0, "groups": {}}
    ps = set()
    while len(ps) < 3:
        ps.add(port())
    qp, tp, gp = ps
    cmd = [str(binary.resolve()), "-M", "c166-test,peripheral-profile=pmb7850", "-cpu", "c166s",
           "-display", "none", "-monitor", "none", "-serial", "none", "-S", "-nic", "none",
           "-qmp", f"tcp:127.0.0.1:{qp},server=on,wait=off",
           "-qtest", f"tcp:127.0.0.1:{tp},server=on,wait=off", "-qtest-log", "NUL",
           "-gdb", f"tcp:127.0.0.1:{gp}", "-icount", "shift=0,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d, (pathlib.Path(d) / "log").open("w+b") as log:
        p = subprocess.Popen(cmd, cwd=binary.resolve().parent, stdout=log, stderr=log)
        try:
            with connect_tcp(qp,p) as qs, connect_tcp(tp,p) as ts, connect_tcp(gp,p) as gs:
                for s in (qs,ts,gs):
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                q = QMP(qs)
                t = qtest(ts)
                def reg(n,v,size=2):
                    if rsp(gs, f"P{n:x}="+v.to_bytes(size,"little").hex()) != "OK":
                        raise RuntimeError("synthetic register setup failed")
                def snapshot():
                    raw = bytes.fromhex(rsp(gs,"g")[:76])
                    return struct.unpack("<I",raw[32:36])[0], struct.unpack("<H",raw[36:38])[0] & 31
                code=0x1c0100
                reg(0x19,0xfc00);reg(0x1a,0xfb00)
                reg(0x12,0x77);reg(0x13,0x78);reg(0x15,3)
                t("writew 0x1dfff8 0x77cd")
                t("writew 0x1e3ff8 0x987c")
                for name,count,expected in cases:
                    prefix_bits={"EXTP":0x4000,"EXTS":0,"EXTSR":0x8000}[name]
                    value=0x78 if name=="EXTP" else 0x1e
                    inst=(0x00d7|prefix_bits|((count-1)<<12),value,
                          0x013d,0x00cc) # JMPR cc_NZ skips one NOP
                    for n in range(10,15):
                        inst+=(0xf0f2|(n<<8),0x3ff8) # MOV Rn,mem
                    end=code+2*len(inst)
                    inst+=(0xff0d,)
                    for i,w in enumerate(inst):
                        t(f"writew 0x{code+2*i:x} 0x{w:x}")
                    reg(0x11,0);reg(0x10,code,4)
                    for attempt in range(4):
                        q.call("cont");time.sleep(.001);q.call("stop")
                        raw=bytes.fromhex(rsp(gs,"g"))
                        pc=struct.unpack("<I",raw[32:36])[0]
                        if pc==end or pc not in range(code,end,2):break
                    actual=list(struct.unpack("<5H",raw[20:30]))
                    ok=pc==end and actual==expected
                    key=f"{name} #{count}"
                    report["groups"][key]={"expected":expected,"actual":actual,"pc":hex(pc),"pass":ok}
                    report["executed"]+=1;report["failed"]+=int(not ok)
                try:
                    q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5) != 0:
                        raise
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
    report["pass"] = report["executed"] == report["selected"] and report["failed"] == 0
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu", type=pathlib.Path)
    p.add_argument("board", type=pathlib.Path)
    p.add_argument("golden", type=pathlib.Path)
    a = p.parse_args()
    result = run(a.qemu,a.board,a.golden)
    print(json.dumps(result,indent=2))
    if not result["pass"]:
        sys.exit(1)
