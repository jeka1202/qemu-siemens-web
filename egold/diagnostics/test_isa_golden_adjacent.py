#!/usr/bin/env python3
"""C166 branch immediately after explicit PSW write, physical C60 corpus.
Synthetic code only; run without single-stepping to exercise translated blocks.
Compare the branch destination against captured hardware path, not inferred flags.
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
    flags=(0,1,2,4,5,8,16,31)
    # First group in adjacent.pl: JMPR, MOV PSW,R6, sixteen
    # conditions x eight measured flag sets. The path is index 26.
    result=[]
    if len(rows)<128: raise ValueError("incomplete corpus")
    for cond in range(16):
        for v in flags:
            row=rows[len(result)]
            if row[0]*2+1!=len(row): raise ValueError("bad record")
            changes=dict(zip(row[1::2],row[2::2]))
            if set(changes)-{5,15,16,26}: raise ValueError("unexpected measured fields")
            taken=changes.get(26,0)==1
            if taken==(15 in changes): raise ValueError("bad path marker")
            result.append(("JMPR",cond,v,taken))
    return result

def run(binary, board, golden):
    cases = reference(golden)
    report = {"synthetic": True, "physical_reference": "C60 adjacent D624F291",
              "scope": "JMPR immediately after MOV PSW,R6, C166S test machine PMB7850 peripherals",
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
                code,dest=0x1c0100,0x1c0180
                reg(0x19,0xfc00)
                reg(0x1a,0xfb00)
                reg(0x15,3)
                # Match the dependency in the physical test: write old PSW
                # from R7, NOP, then MOV PSW,R6 immediately before jump.
                # F6 F7/F6 10 FF encodes MOV mem,reg (PSW at FF10).
                # DPP3 page=3 selects FF10 as in the measured base state.
                prefix=(0xf7f6,0xff10,0x00cc,0xf6f6,0xff10)
                fall=code+2*(len(prefix)+1)
                for loc in (fall,dest):
                    # Self-loop at each destination permits uninterrupted
                    # translation without relying on GDB breakpoint support.
                    t(f"writew 0x{loc:x} 0xff0d")
                for form,cond,flags,taken in cases:
                    branch_at=code+2*len(prefix)
                    inst=prefix+(0x0d|cond<<4|((dest-branch_at-2)//2)<<8,)
                    for i,w in enumerate(inst):
                        t(f"writew 0x{code+2*i:x} 0x{w:x}")
                    reg(6,flags);reg(7,flags^31)
                    reg(0x11,0)
                    reg(0x10,code,4)
                    if snapshot()[0]!=code: raise RuntimeError("initial PC mismatch")
                    # Check the encoding and synthetic state once before
                    # interpreting any uninterrupted execution mismatch.
                    if report["executed"]==0:
                        preflight=[]
                        for _ in range(4):
                            rsp(gs,"s")
                            preflight.append(snapshot())
                        report["preflight"]=preflight
                        if [x[0] for x in preflight]!=[code+4,code+6,code+10,dest]:
                            print(json.dumps(report,indent=2))
                            raise RuntimeError("synthetic PC/encoding preflight failed")
                        reg(6,flags);reg(7,flags^31)
                        reg(0x11,0);reg(0x10,code,4)
                    for attempt in range(4):
                        q.call("cont")
                        time.sleep(.001)
                        q.call("stop")
                        pc,observed_flags=snapshot()
                        if pc in (fall,dest) or pc not in range(code,fall,2):
                            break
                    expected=dest if taken else fall
                    key=COND[cond]
                    group=report["groups"].setdefault(key,{"pass":0,"fail":0})
                    ok=pc==expected and observed_flags==flags
                    group["pass" if ok else "fail"]+=1
                    report["executed"]+=1
                    report["failed"]+=int(not ok)
                    if not ok and len(report.setdefault("first_mismatches",[]))<8:
                        report["first_mismatches"].append({"condition":key,"flags":flags,
                            "expected_taken":taken,"actual_pc":hex(pc),"actual_flags":observed_flags})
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
