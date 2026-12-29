#!/usr/bin/env python3
"""AMD LV128ML real command sequence on C166 16-bit bus with MOVB accesses."""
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

def verify(binary, board, mib, pid, native_upstream=False):
    report = {"mib": mib, "pid": hex(pid), "synthetic": True,
              "upper_address_lines_strapped_low": True, "native_upstream": native_upstream}
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        config = root / "nor-test.toml"
        # A0 and BHE select byte lanes; flash word A0 maps to SoC byte A1.
        wires = 'A21 = "GND"' + (', A22 = "GND"' if mib == 16 else '')
        legacy_prop = '' if native_upstream else ', c166-byte-writes = true'
        config.write_text(board.read_text(encoding="utf-8") + f"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {{ vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200{legacy_prop} }}
pins = {{
    CE = "CS_FLASH_1",
    OE = "RD",
    WE = "WR",
    "A[0..20]" = "A[1..21]",
    {wires},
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
                    def writeb(addr,data):
                        t(f"writeb 0x{addr:x} 0x{data:x}")
                    # Exact byte command sequence used by original C60 firmware.
                    writeb(base+0xaaa,0xaa)
                    writeb(base+0x555,0x55)
                    writeb(base+0xaaa,0x90)
                    report["id"]=[hex(readw(base+n)) for n in (0,2,0x1c,0x1e)]
                    if not native_upstream:
                        report["experimental_c60_id_alias"]=hex(readw(base+8))
                        assert report["experimental_c60_id_alias"]=="0x1"
                    writeb(base,0xf0)
                    report["array_after_id"]=[hex(readw(base+0x100)),hex(readw(base+0x102))]
                    writeb(base+0xaa,0x98)
                    report["qry"]=[hex(readw(base+n*2)) for n in (0x10,0x11,0x12)]
                    report["density"]=hex(readw(base+0x27*2))
                    report["erase_geometry"]=[hex(readw(base+n*2)) for n in range(0x2c,0x31)]
                    report["pri"]=[hex(readw(base+n*2)) for n in range(0x40,0x45)]
                    writeb(base,0xf0)
                    report["array_after"]=[hex(readw(base+0x100)),hex(readw(base+0x102))]
                    assert report["array_before"]==report["array_after_id"]==report["array_after"]==["0x1234","0x5678"]
                    assert report["id"]==["0x1","0x227e","0x2212","0x2200"]
                    assert report["qry"]==["0x51","0x52","0x59"]
                    assert report["density"]=="0x18"
                    assert report["erase_geometry"]==["0x1","0xff","0x0","0x0","0x1"]
                    assert report["pri"]==["0x50","0x52","0x49","0x31","0x33"]
                    if native_upstream:
                        # Match public egold-dev unit/cfi-amd/command-address.c
                        # expectations on a synthetic image, not the phone dump.
                        def id_visible():
                            return [readw(base),readw(base+2)] == [1,0x227e]
                        def query_visible():
                            return [readw(base+n*2) for n in (0x10,0x11,0x12)] == [0x51,0x52,0x59]
                        def reset():
                            writew(base,0xf0)
                        def accepted(cycle,bit):
                            offsets=[0x555,0x2aa,0x555]
                            offsets[cycle] ^= 1<<bit
                            for offset,command in zip(offsets,(0xaa,0x55,0x90)):
                                writew(base+offset*2,command)
                            result=id_visible()
                            reset()
                            return result
                        masks=[sum(1<<bit for bit in range(15) if not accepted(cycle,bit)) for cycle in range(3)]
                        query_mask=0
                        for bit in range(15):
                            writew(base+(0x55^(1<<bit))*2,0x98)
                            if not query_visible():query_mask |= 1<<bit
                            reset()
                        for offset,command in zip((0x555,0x2aa,0x555),(0x12aa,0x3455,0x5690)):
                            writew(base+offset*2,command)
                        high_ignored=id_visible()
                        reset()
                        lanes=[]
                        for lane in (0,1):
                            writeb(base+0xaaa,0xaa)
                            writeb(base+0x554+lane,0x55)
                            writeb(base+0xaaa,0x90)
                            saw=id_visible()
                            writeb(base+lane,0xf0)
                            lanes.append({"lane":lane,"accepted":saw,"reset":not id_visible()})
                            reset()
                        report["physical_reference_command_masks"]=[hex(m) for m in masks]
                        report["physical_reference_query_mask"]=hex(query_mask)
                        report["physical_reference_high_byte_ignored"]=high_ignored
                        report["physical_reference_byte_lanes"]=lanes
                        assert masks==[0x7ff]*3 and query_mask==0xff
                        assert high_ignored and all(row["accepted"] and row["reset"] for row in lanes)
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
    parser.add_argument("--native-upstream",action="store_true")
    a = parser.parse_args()
    results = [verify(a.qemu, a.board, m, pid,a.native_upstream) for m,pid in ((16,0x227e),)]
    s=json.dumps(results,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8")
    print(s)
    assert all(r.get("pass") for r in results), "NOR synthetic bus test not verified"
