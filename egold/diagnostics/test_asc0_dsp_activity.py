#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic ASC0 transmission and real DSP flag readback. No handset image.

PMB7850 references: hwdb a928063a5 INTERRUPTv2 and egold-dev f9381964
unit/dsp/baseband.c. The fixture checks independently sticky flags after
ordinary output, not the timing of individual transitions inside a frame.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from test_itc_physical import QMP, connect_tcp, port, qtest
from test_measured_oak_qemu import check_rom

FINT2, RINT2, SINT2 = 0xe509, 0xe50b, 0xe50c
EVENT_A, EVENT_B = 1 << 6, 1 << 9
BOTH = EVENT_A | EVENT_B
CON, BG, TXB = 0xffb0, 0xfeb4, 0xfeb0


def verify(binary, board, program, data, enabled):
    qp, tp = port(), port()
    while qp == tp:
        tp = port()
    cmd = [str(binary.resolve()), "-M", "generic-board,board=" + str(board.resolve()),
           "-accel", "qtest", "-display", "none", "-monitor", "none",
           "-serial", "none", "-nic", "none", "-qtest-log", os.devnull,
           "-qmp", f"tcp:127.0.0.1:{qp},server=on,wait=off",
           "-qtest", f"tcp:127.0.0.1:{tp},server=on,wait=off",
           "-global", "pmb7850-mailbox.egold-oak-mask-rom=on",
           "-global", "pmb7850-mailbox.egold-oak-paced=on",
           "-global", "pmb7850-mailbox.egold-oak-program=" + str(program.resolve()),
           "-global", "pmb7850-mailbox.egold-oak-data=" + str(data.resolve())]
    env = dict(os.environ, EGOLD_ASC0_DSP_ACTIVITY=str(int(enabled)), EGOLD_NATIVE_SHARED_RAM="1")
    results = {}
    with tempfile.TemporaryDirectory() as tmp, (Path(tmp) / "private.log").open("wb") as log:
        proc = subprocess.Popen(cmd, env=env, cwd=binary.resolve().parent, stdout=log, stderr=log)
        try:
            with connect_tcp(qp, proc) as qs, connect_tcp(tp, proc) as ts:
                q, t = QMP(qs), qtest(ts)

                def write(addr, v):
                    t(f"writew 0x{addr:x} 0x{v:x}")

                def read(addr):
                    return int(t(f"readw 0x{addr:x}").split()[1], 16)

                def advance():
                    t("clock_step 500000")

                for a, v in ((0xf018, 0x0e82), (0xf118, 0x14bf),
                             (0xf014, 0x0ef0), (0xf114, 0x14bf),
                             (0xefe0, 1), (0xefe0, 0)):
                    write(a, v)
                advance()
                results["rom_ready"] = read(0xe800) == 0x1203 and read(0xe802) == 0xa030

                def dsp(addr, v=None):
                    if v is not None:
                        write(0xe806, v)
                    for a, w in ((0xe800, 4 if v is None else 1), (0xe802, addr),
                                 (0xe804, 1), (0xef3a, 1), (0xf1b2, 1), (0xf1b2, 0)):
                        write(a, w)
                    advance()
                    if read(0xef3e) & 1:
                        raise AssertionError("synthetic DSP transfer did not complete")
                    return read(0xe806)

                dsp(RINT2, BOTH)
                results["idle"] = not (dsp(FINT2) & BOTH)
                write(CON, 0)
                write(BG, 7)
                write(CON, 0xc001)  # Internal loopback, no physical TX.
                write(TXB, 0x55)
                advance()
                results["loopback_quiet"] = not (dsp(FINT2) & BOTH)
                write(CON, 0)
                write(CON, 0x8001)
                # Preserve an independent existing request throughout the test.
                dsp(SINT2, 1)
                for sample in (0x55, 0xaa):
                    write(TXB, sample)
                    advance()
                expected = BOTH if enabled else 0
                results["transmit"] = (dsp(FINT2) & (BOTH | 1)) == (expected | 1)
                dsp(RINT2, EVENT_A)
                results["separate_ack"] = (dsp(FINT2) & (BOTH | 1)) == ((expected & EVENT_B) | 1)
                dsp(RINT2, EVENT_B)
                results["no_retrigger_on_idle"] = (dsp(FINT2) & (BOTH | 1)) == 1
                write(TXB, 0x70)
                advance()
                results["rearm"] = (dsp(FINT2) & BOTH) == expected
                write(0xefe0, 1)
                write(TXB, 0x50)
                advance()
                write(0xefe0, 0)
                advance()
                results["reset_quiet"] = (dsp(FINT2) & BOTH) == 0
                q.call("quit")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    print(json.dumps({"link": enabled, "checks": results}))
    if not all(results.values()):
        raise AssertionError("ASC0 to DSP flag test failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("binary", "board", "program", "data"):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    check_rom(a.program, 0xf000, "736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data, 0x9000, "f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    for link in (False, True):
        verify(a.binary, a.board, a.program, a.data, link)
