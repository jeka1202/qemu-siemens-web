#!/usr/bin/env python3
"""Indirect branch/conditional CALL stack outcome vs physical C60 flow corpus on frozen 0.125.
Synthetic, one JMPI/CALLA/CALLI instruction per case. No phone firmware or
device-specific data. PC, flags, SP and one ordinary synthetic return word.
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
    # Next three groups after the already tested JMPR/JMPA. Index 26
    # is the exit path, index 25 the SP, index 51 top pushed word.
    result = []
    for form in ("JMPI", "CALLA", "CALLI"):
        for cond in range(16):
            for flags in range(32):
                row = rows[1024+len(result)]
                if row[0] * 2 + 1 != len(row):
                    raise ValueError("invalid golden row")
                changes = dict(zip(row[1::2], row[2::2]))
                if set(changes) - {5,15,16,25,26,51} or changes.get(26, 0) not in (0, 1):
                    raise ValueError("unexpected golden flow state")
                taken = changes.get(26, 0) == 1
                if taken == (15 in changes):
                    raise ValueError("invalid upstream path marker")
                call = form.startswith("CALL")
                if call and taken:
                    # Original corpus code is segment offset 0100; CALLI has
                    # a preamble, so the return offsets differ by relocation.
                    if changes.get(25) != 0xfd5e or changes.get(51) != (0x104 if form=="CALLA" else 0x10c):
                        raise ValueError("unexpected physical stack result")
                elif 25 in changes or 51 in changes:
                    raise ValueError("unexpected physical stack change")
                result.append((form, cond, flags, taken, call and taken))
    if [sum(r[3] for r in result[i:i+32]) for i in range(0,1536,32)] != [32,8,16,16,16,16,16,16,16,16,8,24,16,16,8,24]*3:
        raise ValueError("physical reference groups changed")
    return result

def run(binary, board, golden):
    cases = reference(golden)
    report = {"synthetic": True, "physical_reference": "C60 flow B8D0C750",
              "scope": "JMPI/CALLA/CALLI path, PSW and relative stack effects; all 32 flags",
              "selected": len(cases), "executed": 0, "failed": 0, "groups": {},
              "failure_component_counts": {"destination":0,"psw":0,"sp":0,"word":0}}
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
                    raw = bytes.fromhex(rsp(gs,"g")[:112])
                    return (struct.unpack("<I",raw[32:36])[0], struct.unpack("<H",raw[36:38])[0] & 31,
                            struct.unpack("<H",raw[54:56])[0])
                code, dest = 0xf300, 0xf380
                # Same RAM-only initialization as prior native nested-call fixture.
                t("writew 0xfe18 0xa")
                t("writew 0xff14 0x480")
                for i,v in ((0x21,0x9680),(0x15,3),(0x19,0xfa00),(0x1b,0xf600),(0x1c,0xfdfe)):
                    reg(i,v)
                # Physical reference layout.h: STKSZ=512 words maps FD60
                # to F960. Observe the real physical top word F95E, not FD5E.
                sp, sentinel, top = 0xfd60, 0xa5c3, 0xf95e
                # Retire dummy NOPs after CP/SYSCON initialization, so the
                # first independent indirect case does not see an old bank.
                t("writew 0xf3c0 0xcc")
                t("writew 0xf3c2 0xcc")
                reg(0x11,0)
                reg(0x10,0xf3c0,4)
                rsp(gs,"s")
                rsp(gs,"s")
                if snapshot()[0] != 0xf3c4:
                    raise RuntimeError("fixture setup NOPs did not retire")
                for form, cond, flags, taken, pushed in cases:
                    if form == "JMPI":
                        inst = (0x9c | cond<<12 | 5<<8,)
                    elif form == "CALLA":
                        inst = (0xca | cond<<12, dest)
                    else:
                        inst = (0xab | cond<<12 | 5<<8,)
                    reg(5,dest)
                    reg(0x1a,sp)
                    t(f"writew 0x{top:x} 0x{sentinel:x}")
                    for i,w in enumerate(inst):
                        t(f"writew 0x{code+2*i:x} 0x{w:x}")
                    reg(0x11, flags)
                    reg(0x10, code, 4)
                    if snapshot() != (code, flags, sp):
                        raise RuntimeError("synthetic branch initial state mismatch")
                    rsp(gs,"s")
                    pc, observed_flags, observed_sp = snapshot()
                    stored = int(t(f"readw 0x{top:x}").split()[1],16)
                    expected = dest if taken else code+2*len(inst)
                    key = form + " " + COND[cond]
                    group = report["groups"].setdefault(key, {"pass":0,"fail":0})
                    checks = {"destination":pc == expected, "psw":observed_flags == flags,
                              "sp":observed_sp == sp - (2 if pushed else 0),
                              "word":stored == (code+2*len(inst) if pushed else sentinel)}
                    for component,passed in checks.items():
                        report["failure_component_counts"][component] += int(not passed)
                    ok = all(checks.values())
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
