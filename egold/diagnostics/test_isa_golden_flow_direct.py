#!/usr/bin/env python3
"""Direct C166 condition selection vs physical C60 flow corpus on frozen 0.125.
Synthetic, one JMPR or JMPA instruction per case. No phone firmware or
device-specific data. Only PC destination is compared, not full CPU state.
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

root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / "windows"))
sys.path.insert(0, str(root / "nor"))
from win_smoke import QMP, connect_tcp, port
from test_w30 import qtest
from c60_identity_boot import rsp

COND = ("cc_uc", "cc_net", "cc_z", "cc_nz", "cc_v", "cc_nv", "cc_n", "cc_nn",
        "cc_c", "cc_nc", "cc_sgt", "cc_sle", "cc_slt", "cc_sge", "cc_ugt", "cc_ule")

def reference(golden):
    text = golden.read_text(encoding="utf-8")
    if not re.search(r"ISA_GOLDEN_HASH 0xB8D0C750\b", text):
        raise ValueError("unexpected physical flow corpus revision")
    rows = [[int(w.strip(), 0) for w in line.split(",")]
            for line in re.findall(r"^\s*\.word\s+([^\r\n]+)", text, re.M)]
    if len(rows) != 2865:
        raise ValueError("unexpected physical flow corpus size")
    # At the pinned revision flow.pl enumerates JMPR, then JMPA; both
    # iterate the 16 conditions, varying PSW 0..31. Index 26 is path.
    result = []
    for form in ("JMPR", "JMPA"):
        for cond in range(16):
            for flags in range(32):
                row = rows[len(result)]
                if row[0] * 2 + 1 != len(row):
                    raise ValueError("invalid golden row")
                changes = dict(zip(row[1::2], row[2::2]))
                if set(changes) - {15, 16, 26} or changes.get(26, 0) not in (0, 1):
                    raise ValueError("unexpected golden flow state")
                taken = changes.get(26, 0) == 1
                if taken == (15 in changes):
                    raise ValueError("invalid upstream path marker")
                result.append((form, cond, flags, taken))
    if [sum(r[3] for r in result[i:i+32]) for i in range(0,1024,32)] != [32,8,16,16,16,16,16,16,16,16,8,24,16,16,8,24]*2:
        raise ValueError("physical reference groups changed")
    return result

def run(binary, board, golden):
    cases = reference(golden)
    report = {"synthetic": True, "physical_reference": "C60 flow B8D0C750",
              "scope": "JMPR and JMPA destination, all 32 PSW combinations per condition",
              "selected": len(cases), "executed": 0, "failed": 0, "groups": {}}
    ps = set()
    while len(ps) < 3:
        ps.add(port())
    qp, tp, gp = ps
    cmd = [str(binary.resolve()), "-M", "generic-board,board=" + str(board.resolve()),
           "-display", "none", "-monitor", "none", "-serial", "none", "-S", "-nic", "none",
           "-qmp", f"tcp:127.0.0.1:{qp},server=on,wait=off",
           "-qtest", f"tcp:127.0.0.1:{tp},server=on,wait=off", "-qtest-log", "NUL",
           "-gdb", f"tcp:127.0.0.1:{gp}", "-icount", "shift=7,align=off,sleep=off"]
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
                code, dest = 0xf300, 0xf380
                # Documented instruction encodings: JMPR cc, signed relative
                # word offset; JMPA cc, 16-bit segment-local address.
                reg(0x19,0xfc00)
                reg(0x1a,0xfb00)
                for form, cond, flags, taken in cases:
                    if form == "JMPR":
                        inst = (0x0d | cond<<4 | ((dest-code-2)//2)<<8,)
                    else:
                        inst = (0xea | cond<<12, dest)
                    for i,w in enumerate(inst):
                        t(f"writew 0x{code+2*i:x} 0x{w:x}")
                    reg(0x11, flags)
                    reg(0x10, code, 4)
                    if snapshot() != (code, flags):
                        raise RuntimeError("synthetic branch initial state mismatch")
                    rsp(gs,"s")
                    pc, observed_flags = snapshot()
                    expected = dest if taken else code+2*len(inst)
                    key = form + " " + COND[cond]
                    group = report["groups"].setdefault(key, {"pass":0,"fail":0})
                    ok = pc == expected and observed_flags == flags
                    group["pass" if ok else "fail"] += 1
                    report["executed"] += 1
                    report["failed"] += int(not ok)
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
