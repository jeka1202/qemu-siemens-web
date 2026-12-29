#!/usr/bin/env python3
"""Windows native QEMU / Intel J3A 8 MiB diagnostic.

No proprietary flash image and no boot of phone firmware. Tests actual
QEMU flash queries through the first 4 MiB of an E-Gold 16-bit bus.
"""
import argparse, json, pathlib, socket, subprocess, tempfile, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "windows"))
from win_smoke import QMP, connect_tcp, port

def qtest(sock):
    io = sock.makefile("rwb")
    def call(command):
        io.write(command.encode() + b"\n")
        io.flush()
        reply = io.readline().decode().strip()
        if not reply.startswith("OK"):
            raise RuntimeError(command + ": " + reply)
        return reply
    return call

def verify(binary, board, mib, pid, wide_commands=False):
    report = {"mib": mib, "pid": hex(pid), "synthetic": True,
              "upper_address_line_strapped_low": True,"wide_commands":wide_commands}
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        config = root / "nor-test.toml"
        # A0 and BHE select byte lanes; flash word A0 maps to SoC byte A1.
        
        config.write_text(board.read_text(encoding="utf-8") + f"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {{ vid = 0x0089, pid = 0x{pid:04x} }}
pins = {{
    CE = "CS_FLASH_1",
    OE = "RD",
    WE = "WR",
    "A[0..20]" = "A[1..21]",
    A21 = "GND",
    "DQ[0..15]" = "D[0..15]",
}}
""", encoding="utf-8")
        flash = root / "synthetic.bin"
        # An independently created test image. Read-only backend; never write user dumps.
        image = bytearray(b"\xff") * (mib * 1024 * 1024)
        image[0x100:0x104] = b"\x34\x12\x78\x56"
        flash.write_bytes(image)
        qp, tp = port(), port()
        while tp == qp:
            tp = port()
        cmd = [str(binary.resolve()), "-M",
               "generic-board,board=" + str(config) + ",fullflash=nor-disk",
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
                    def readw(addr):
                        return int(t(f"readw 0x{addr:x}").split()[1], 16)
                    def writew(addr, data):
                        t(f"writew 0x{addr:x} 0x{data:x}")
                    report["size"] = q.call("qom-get", {"path": "/machine/peripheral/FLASH0", "property": "size"})
                    assert report["size"] == len(image)
                    # EBU base 0xFE18, BUSCON0 offset 0xF4; 16-bit demux, enabled.
                    writew(0xff0c, 0xc480)
                    report["buscon0"] = hex(readw(0xff0c))
                    base = 0x400000
                    report["array_before"] = [hex(readw(base + 0x100)), hex(readw(base + 0x102))]
                    writew(base, 0x90)
                    report["id"] = [hex(readw(base)), hex(readw(base + 2))]
                    writew(base, 0xff)
                    writew(base + 0xaa, 0x98)
                    report["qry"] = [hex(readw(base + n*2)) for n in (0x10,0x11,0x12)]
                    report["density"] = hex(readw(base + 0x27 * 2))
                    report["pri"] = [hex(readw(base + n*2)) for n in (0x31,0x32,0x33)]
                    report["erase_geometry"] = [hex(readw(base + n*2)) for n in (0x2c,0x2d,0x2e,0x2f,0x30)]
                    writew(base, 0xff)
                    report["array_after"] = [hex(readw(base + 0x100)),hex(readw(base + 0x102))]
                    assert report["array_before"] == report["array_after"] == ["0x1234", "0x5678"]
                    assert report["id"] == ["0x89",hex(pid)]
                    assert report["qry"] == ["0x51","0x52","0x59"]
                    assert report["density"] == ("0x17" if mib == 8 else "0x18")
                    assert report["pri"] == ["0x50","0x52","0x49"]
                    assert report["erase_geometry"] == ["0x1","0x3f","0x0","0x0","0x2"]
                    if wide_commands:
                        # Intel 290667-011 Table 4 note 6: D15:8 are
                        # don't-care for x16 command writes only. All
                        # addresses/data here are synthetic public commands.
                        writew(base,0xa590)
                        report["wide_id"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(base,0x00ff) # ordinary recovery for independent checks
                        writew(base+0xaa,0x5a98)
                        report["wide_qry"]=[hex(readw(base+n*2)) for n in (0x10,0x11,0x12)]
                        writew(base+0xaa,0x0098)
                        writew(base,0xccff)
                        report["wide_array"]=[hex(readw(base+0x100)),hex(readw(base+0x102))]
                        writew(base,0x00ff)
                        report["wide_pass"]=(report["wide_id"]==["0x89",hex(pid)] and
                            report["wide_qry"]==["0x51","0x52","0x59"] and
                            report["wide_array"]==["0x1234","0x5678"])
                        if not report["wide_pass"]:
                            raise AssertionError("J3A wide command decoding differs from Table 4")
                    report["pass"] = True
                    q.call("quit")
            except Exception as e:
                report["error"] = repr(e)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=3)
                    except subprocess.TimeoutExpired: proc.kill(); proc.wait()
                log.seek(0)
                report["log_tail"] = log.read()[-2000:].decode(errors="replace")
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=pathlib.Path)
    parser.add_argument("board", type=pathlib.Path)
    parser.add_argument("--report", type=pathlib.Path, required=True)
    parser.add_argument("--wide-commands",action="store_true")
    a = parser.parse_args()
    results = [verify(a.qemu, a.board, m, pid,a.wide_commands) for m,pid in ((8,0x0017),)]
    s=json.dumps(results,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8")
    print(s)
    assert all(r.get("pass") for r in results), "NOR synthetic bus test not verified"
