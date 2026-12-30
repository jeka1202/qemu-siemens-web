"""Windows CPU fixture with independent RAM instructions and NO flash input."""
import argparse
import os
import re
import pathlib
import subprocess
import tempfile
import time

from test_itc_physical import QMP, connect_tcp, port, qtest, rsp
from lcd_call_trace import GAP, TRACE, edge, set_observation, trace_pc

# Consecutive NOPs, nested CALLA/CALLR/CALLS, matching RETS/RET/RET,
# two NOPs and a self-loop. No debugger breakpoint that could split a TB.
PROGRAM = {
    0xf300: (0xcc, 0xcc, 0xca, 0xf320, 0xcc, 0xcc, 0xff0d),
    0xf320: (0x07bb, 0xcb),
    0xf330: (0xda, 0xf340, 0xcb),
    0xf340: (0xcc, 0xdb),
}
EXPECTED = (0xf300, 0xf302, 0xf304, 0xf320, 0xf330, 0xf340, 0xf342,
            0xf334, 0xf322, 0xf308, 0xf30a, 0xf30c)


def check(binary, board, verify_control_kind=False):
    ports = set()
    while len(ports) < 3:
        ports.add(port())
    qp, tp, gp = ports
    with tempfile.TemporaryDirectory() as directory:
        log = pathlib.Path(directory) / "local.log"
        cmd = [str(binary.resolve()), "-M", "generic-board,board=" + str(board.resolve()),
               "-display", "none", "-serial", "none", "-monitor", "none", "-S", "-nic", "none",
               "-qmp", f"tcp:127.0.0.1:{qp},server=on,wait=off",
               "-qtest", f"tcp:127.0.0.1:{tp},server=on,wait=off", "-qtest-log", "NUL",
               "-gdb", f"tcp:127.0.0.1:{gp}", "-d", "int,guest_errors", "-D", str(log),
               "-accel", "tcg,thread=single,vcpu-timers=on,tb-size=32"]
        env=os.environ.copy()
        env.pop("EGOLD_DISPLAY_CONTROL_KIND",None)
        if verify_control_kind:env["EGOLD_DISPLAY_CONTROL_KIND"]="1"
        p = subprocess.Popen(cmd, cwd=binary.resolve().parent, env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with connect_tcp(qp, p) as qs, connect_tcp(tp, p) as ts, connect_tcp(gp, p) as gs:
                q = QMP(qs)
                t = qtest(ts)

                def reg(i, v, n=2):
                    if rsp(gs, f"P{i:x}=" + v.to_bytes(n, "little").hex()) != "OK":
                        raise RuntimeError("fixture initialization failed")

                # Same RAM-only CPU initialization as test_itc_physical.py.
                t("writew 0xfe18 0xa")
                t("writew 0xff14 0x480")
                for i, v in ((0x21, 0x9680), (0x15, 3), (0x19, 0xfa00), (0x1a, 0xfd60),
                             (0x1b, 0xf600), (0x1c, 0xfdfe), (0x11, 0)):
                    reg(i, v)
                for address, words in PROGRAM.items():
                    for i, word in enumerate(words):
                        t(f"writew {address + i * 2:#x} {word:#x}")
                reg(0x10, 0xf300, 4)
                # Detaching GDB can resume execution by itself.
                set_observation(q, True)
                print("Single instruction mode acknowledged:", "one-insn-per-tb: on" in q.hmp("info jit"))
                rsp(gs, "D")
                q.call("cont")
                # A fixed sleep can stop the Windows runner in the middle of
                # the sequence. Wait for the loop to fill one log buffer.
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline and log.stat().st_size < 8192:
                    time.sleep(.01)
                q.call("stop")
                set_observation(q, False)
                try:
                    q.call("quit")
                except (ConnectionResetError, EOFError):
                    pass
                p.wait(timeout=5)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        with log.open(encoding="utf-8", errors="replace") as stream:
            observed = []
            observed_kinds=[]
            parsed = single = correct = 0
            for line in stream:
                m=re.fullmatch(r"egold-display-control kind=([0-8])\s*",line)
                if m:observed_kinds.append(int(m[1]))
                if "Trace " in line:
                    m = TRACE.search(line)
                    if m:
                        parsed += 1
                        single += (int(m[3], 16) & 0x1ff) == 1
                        correct += int(m[1], 16) == EXPECTED[len(observed)]
                    observed.append(trace_pc(line))
                    if len(observed) == len(EXPECTED):
                        break
        print("Synthetic dispatches parsed, single, expected, rejected:",
              parsed, single, correct, observed.count(GAP))
        if tuple(observed) != EXPECTED:
            raise RuntimeError("one-insn trace or nested synthetic program mismatch")
        ram = bytearray(0x80)
        for address, words in PROGRAM.items():
            for i, word in enumerate(words):
                offset = address - EXPECTED[0] + i * 2
                ram[offset:offset+2] = word.to_bytes(2, "little")
        calls = []
        events = []
        for pc, dest in zip(observed, observed[1:]):
            kind, cont = edge(ram, EXPECTED[0], pc, dest)
            if kind == "step":
                continue
            events.append(kind)
            if cont:
                calls.append(cont)
            elif not calls or calls.pop() != dest:
                raise RuntimeError("synthetic continuation mismatch")
        if calls or events != ["CALLA", "CALLR", "CALLS", "RETS", "RET", "RET"]:
            raise RuntimeError("synthetic event mismatch")
        print("Synthetic C166: 12 consecutive dispatches, three nested calls and returns verified")
        if verify_control_kind:
            if observed_kinds != [0,1,2,6,5,5]:
                raise RuntimeError("runtime control category fixture mismatch")
            print("Synthetic low-address runtime CALL/RET categories: six expected events verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=pathlib.Path)
    parser.add_argument("board", type=pathlib.Path)
    parser.add_argument("--verify-control-kind",action="store_true")
    args = parser.parse_args()
    check(args.binary, args.board,args.verify_control_kind)
