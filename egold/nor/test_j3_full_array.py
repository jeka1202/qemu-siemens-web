#!/usr/bin/env python3
"""Independent ordinary-array address audit on the frozen 0.125 native binary.
Synthetic 8 MiB only. No handset firmware, factory area, ID or protection
access; no emulated flash data writes, no guest execution.
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "windows"))
from win_smoke import QMP, connect_tcp, port
from test_j3 import qtest


def run(binary, board):
    report = {"synthetic": True, "ordinary_read_only": True,
              "capacity_mib": 8, "sector_samples": 64,
              "array_words_match": 0, "byte_lanes_match": 0}
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        cfg = root / "board.toml"
        config = board.read_text(encoding="utf-8")
        # Match the C55 trial's external RAM and flash wiring, including A21.
        for before, after in (
            ("size = 0x200000", "size = 0x80000"),
            ('"A[0..19]" = "A[1..20]"', '"A[0..17]" = "A[1..18]"'),
            ('CS1 = "CS_SRAM"', 'CS2 = "CS_SRAM"'),
        ):
            if config.count(before) != 1:
                raise ValueError("fixture board layout changed")
            config = config.replace(before, after)
        cfg.write_text(config + """
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""", encoding="utf-8")
        size = 8 * 1024 * 1024
        image = bytearray(b"\xff") * size
        # Distinct ordinary words, including both ends of each 128 KiB sector.
        samples = {}
        for sector in range(64):
            for j, offset in enumerate((0x100, 0x1fffe)):
                pos = sector * 0x20000 + offset
                value = 0x4000 + 2 * sector + j
                image[pos:pos+2] = value.to_bytes(2, "little")
                samples[pos] = value
        flash = root / "synthetic.bin"
        flash.write_bytes(image)
        qp, tp = port(), port()
        while tp == qp:
            tp = port()
        cmd = [str(binary.resolve()), "-M",
               "generic-board,board=" + str(cfg) + ",fullflash=nor-disk",
               "-blockdev", "driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename=" + str(flash),
               "-display", "none", "-monitor", "none", "-serial", "none", "-S",
               "-qmp", f"tcp:127.0.0.1:{qp},server=on,wait=off",
               "-qtest", f"tcp:127.0.0.1:{tp},server=on,wait=off"]
        with (root / "qemu.log").open("w+b") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log, cwd=binary.resolve().parent)
            try:
                with connect_tcp(qp, proc) as qs, connect_tcp(tp, proc) as ts:
                    q = QMP(qs)
                    t = qtest(ts)
                    def read(kind, addr):
                        return int(t(f"read{kind} 0x{addr:x}").split()[1], 16)
                    report["size_ok"] = q.call("qom-get", {"path": "/machine/peripheral/FLASH0", "property": "size"}) == size
                    # Ordinary external-bus controller setup only, same as test_j3.
                    t("writew 0xff0c 0xc480")
                    for offset, value in samples.items():
                        addr = 0x800000 + offset
                        report["array_words_match"] += int(read("w", addr) == value)
                        report["byte_lanes_match"] += int(read("b", addr) == (value & 0xff))
                        report["byte_lanes_match"] += int(read("b", addr + 1) == (value >> 8))
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
        report["backing_unchanged"] = hashlib.sha256(flash.read_bytes()).digest() == hashlib.sha256(image).digest()
        report["pass"] = (report["size_ok"] and report["array_words_match"] == 128
                          and report["byte_lanes_match"] == 256 and report["backing_unchanged"])
    return report

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu", type=pathlib.Path)
    p.add_argument("board", type=pathlib.Path)
    a = p.parse_args()
    result = run(a.qemu, a.board)
    print(json.dumps(result, indent=2))
    if not result["pass"]:
        sys.exit(1)
