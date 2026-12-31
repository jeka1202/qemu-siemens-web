#!/usr/bin/env python3
"""Windows native QEMU / Intel J3A 8 MiB diagnostic.

No proprietary flash image and no boot of phone firmware. Tests actual
QEMU flash queries through the first 4 MiB of an E-Gold 16-bit bus.
"""
import argparse, json, pathlib, socket, subprocess, tempfile, sys, os, time, re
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

def verify(binary, board, mib, pid, wide_commands=False,pcl_gate=False,protection_fixture=False,ordinary_buffer_fixture=False,busy_array_reject=False,buffer_bounds_fixture=False,ordinary_wide=False):
    report = {"mib": mib, "pid": hex(pid), "synthetic": True,
              "upper_address_line_strapped_low": True,"wide_commands":wide_commands,"pcl_gate":pcl_gate,"protection_fixture":protection_fixture}
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        config = root / "nor-test.toml"
        # A0 and BHE select byte lanes; flash word A0 maps to SoC byte A1.
        
        board_text=board.read_text(encoding="utf-8")
        if pcl_gate:
            assert board_text.count("[gpio.aliases]")==1
            board_text=board_text.replace("[gpio.aliases]","[gpio.aliases]\nPCL_CS0_WRITE_ALLOWED = \"FLASH_WRITE_ALLOWED\"")
        gate_prop=", pcl-write-gate = true" if pcl_gate else ""
        # Arbitrary marker for independently generated synthetic NOR only.
        # Never substitute this into a handset image or actual device state.
        marker=bytes(range(0x10,0x20))
        if protection_fixture:gate_prop+=', otp0-data = "'+marker.hex()+'"'
        gate_pin='    PCL_WRITE_ALLOWED = "FLASH_WRITE_ALLOWED",\n' if pcl_gate else ""
        config.write_text(board_text + f"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {{ vid = 0x0089, pid = 0x{pid:04x}{gate_prop} }}
pins = {{
    CE = "CS_FLASH_1",
    OE = "RD",
    WE = "WR",
    "A[0..20]" = "A[1..21]",
    A21 = "GND",
    "DQ[0..15]" = "D[0..15]",
{gate_pin}}}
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
        category_log=root/"category.log"
        env=os.environ.copy();env.pop("EGOLD_DISPLAY_NOR_CATEGORIES",None)
        if ordinary_buffer_fixture:
            if protection_fixture or pcl_gate:raise ValueError("ordinary synthetic fixture only")
            env["EGOLD_DISPLAY_NOR_CATEGORIES"]="1"
            cmd+=["-d","guest_errors","-D",str(category_log)]
        with (root / "qemu.log").open("w+b") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=log, cwd=binary.resolve().parent,env=env)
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
                    if pcl_gate:
                        # Test genuine command inhibition on synthetic readonly
                        # flash, not data programming or protection changes.
                        gate={}
                        gate["reset"]=readw(0xf13e)
                        writew(base,0x90)
                        gate["disabled_id"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(0xf13e,0x60)
                        gate["cs1_only_latch"]=readw(0xf13e)
                        writew(base,0x90)
                        gate["cs1_only_id"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(0xf13e,0x07)
                        gate["invalid_code_latch"]=readw(0xf13e)
                        writew(base,0x90)
                        gate["invalid_code_id"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(0xf13e,0x06)
                        gate["cs0_enabled_latch"]=readw(0xf13e)
                        writew(base,0x90)
                        gate["enabled_id"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(0xf13e,0)
                        writew(base,0xff)
                        gate["disabled_exit_rejected"]=[hex(readw(base)),hex(readw(base+2))]
                        writew(0xf13e,0x06)
                        writew(base,0xff)
                        gate["enabled_exit_array"]=[hex(readw(base+0x100)),hex(readw(base+0x102))]
                        assert gate["reset"]==0 and gate["cs1_only_latch"]==0x60 and gate["invalid_code_latch"]==7 and gate["cs0_enabled_latch"]==6
                        assert gate["disabled_id"]==gate["invalid_code_id"]==gate["cs1_only_id"]==["0xffff","0xffff"]
                        assert gate["enabled_id"]==gate["disabled_exit_rejected"]==["0x89",hex(pid)]
                        assert gate["enabled_exit_array"]==["0x1234","0x5678"]
                        report["pcl_gate_checks"]=gate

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
                    if protection_fixture:
                        # Intel J3A §8.6, Figure 6 / Table 8: ID plane
                        # lock and two 64-bit fields separate from array.
                        before=[readw(base+n*2) for n in range(0x81,0x89)]
                        writew(base,0x90)
                        observed=[readw(base+n*2) for n in range(0x81,0x89)]
                        expected=[int.from_bytes(marker[i:i+2],"little") for i in range(0,16,2)]
                        writew(base,0xff)
                        after=[readw(base+n*2) for n in range(0x81,0x89)]
                        report["synthetic_region_separation"]={
                            "factory_marker_visible":observed[:4]==expected[:4],
                            "user_marker_visible":observed[4:]==expected[4:],
                            "array_distinct":before!=observed,
                            "array_restored":after==before,
                            "array_file_unchanged":flash.read_bytes()==image}
                        assert all(report["synthetic_region_separation"].values())
                    if ordinary_buffer_fixture:
                        # Intel documented ordinary buffered programming on
                        # independently generated erased dummy array only.
                        addr=base+0x200
                        writew(addr,0xa5e8 if ordinary_wide else 0xe8)
                        writew(addr,0)
                        writew(addr,0x1357)
                        writew(addr,0x5ad0 if ordinary_wide else 0xd0)
                        if busy_array_reject:
                            # CPU is paused, WSM should remain active. A
                            # documented J3A Read Array command must not be
                            # recognized until operation complete or suspended.
                            prior=readw(addr)
                            assert not (prior & 0x80)
                            writew(addr,0xccff if ordinary_wide else 0xff)
                            after=readw(base+0x100)
                            assert after==prior and after!=0x1234
                            report["busy_read_array_ignored"]=True
                        q.call("cont")
                        time.sleep(.04)
                        q.call("stop")
                        ready=bool(readw(addr)&0x80)
                        writew(addr,0xff)
                        assert ready and readw(addr)==0x1357 and flash.read_bytes()==image
                        report["ordinary_buffer_fixture_verified"]=True
                        if ordinary_wide:
                            addr2=base+0x210
                            writew(addr2,0xa540)
                            writew(addr2,0xabcd) # high byte is data, not command
                            q.call("cont")
                            time.sleep(.04)
                            q.call("stop")
                            assert readw(addr2)&0x80
                            writew(addr2,0xff)
                            assert readw(addr2)==0xabcd and flash.read_bytes()==image
                            report["ordinary_wide_data_preserved"]=True
                    if buffer_bounds_fixture:
                        # Independent erased dummy, no boot or original data.
                        addr=base+0x300
                        # Seventeen words exceeds J3A's sixteen-word buffer.
                        writew(addr,0xe8)
                        writew(addr,0x10)
                        assert readw(addr)&0xb0==0xb0
                        writew(addr,0x50)
                        writew(addr,0xff)
                        assert readw(addr)==0xffff
                        # A second word outside the declared two-word window
                        # is invalid even when it remains within the block.
                        writew(addr,0xe8)
                        writew(addr,1)
                        writew(addr,0x2468)
                        writew(addr+4,0x1357)
                        assert readw(addr)&0xb0==0xb0
                        writew(addr,0x50)
                        writew(addr,0xff)
                        assert all(readw(addr+i)==0xffff for i in (0,2,4))
                        # The legal ordinary two-word window must still work.
                        writew(addr,0xe8)
                        writew(addr,1)
                        writew(addr,0x2468)
                        writew(addr+2,0x1357)
                        writew(addr,0xd0)
                        q.call("cont")
                        time.sleep(.04)
                        q.call("stop")
                        assert readw(addr)&0xb0==0x80
                        writew(addr,0xff)
                        assert [readw(addr+i) for i in (0,2,4)]==[0x2468,0x1357,0xffff]
                        assert flash.read_bytes()==image
                        report["ordinary_buffer_bounds_verified"]=True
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
                if ordinary_buffer_fixture:
                    events=[]
                    if category_log.exists():
                        for line in category_log.read_text(errors="replace").splitlines():
                            m=re.fullmatch(r"egold-display-nor ns=(-?\d+) event=(setup|submit|complete) failed=([01])",line)
                            if m:events.append((int(m[1]),m[2],int(m[3])))
                    # The fixed setup/submit hooks describe buffered programming;
                    # the completion hook covers both buffer and single-word operations.
                    expected=["setup","submit","complete"]+(
                        ["complete"] if ordinary_wide else [])
                    valid=([x[1] for x in events]==expected and
                           all(x[2]==0 for x in events) and
                           all(x[0]<=y[0] for x,y in zip(events,events[1:])))
                    report["fixed_ordinary_nor_categories_verified"]=valid
                    report["fixed_ordinary_nor_categories"]=[x[1] for x in events]
                    if ordinary_wide:
                        phases=[]
                        if category_log.exists():
                            for line in category_log.read_text(errors="replace").splitlines():
                                m=re.fullmatch(r"egold-j3-upper: ns=(-?\d+) phase=([123])",line)
                                if m:phases.append((int(m[1]),int(m[2])))
                        # E8 setup, D0 confirm, FF during busy (if tested),
                        # then 40 word setup. No count/data may be decoded.
                        expected_phases=[1,2]+([3] if busy_array_reject else [])+[1]
                        report["ordinary_wide_phases"]=[x[1] for x in phases]
                        valid=valid and report["ordinary_wide_phases"]==expected_phases and all(
                            x[0]<=y[0] for x,y in zip(phases,phases[1:]))
                    report["pass"]=report.get("pass") is True and valid
    return report

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu", type=pathlib.Path)
    parser.add_argument("board", type=pathlib.Path)
    parser.add_argument("--report", type=pathlib.Path, required=True)
    parser.add_argument("--wide-commands",action="store_true")
    parser.add_argument("--pcl-gate",action="store_true")
    parser.add_argument("--protection-fixture",action="store_true")
    parser.add_argument("--ordinary-buffer-fixture",action="store_true")
    parser.add_argument("--busy-array-reject",action="store_true")
    parser.add_argument("--buffer-bounds-fixture",action="store_true")
    parser.add_argument("--ordinary-wide",action="store_true")
    a = parser.parse_args()
    if a.busy_array_reject and not a.ordinary_buffer_fixture:parser.error("requires ordinary dummy fixture")
    results = [verify(a.qemu, a.board, m, pid,a.wide_commands,a.pcl_gate,a.protection_fixture,a.ordinary_buffer_fixture,a.busy_array_reject,a.buffer_bounds_fixture,a.ordinary_wide) for m,pid in ((8,0x0017),)]
    s=json.dumps(results,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8")
    print(s)
    assert all(r.get("pass") for r in results), "NOR synthetic bus test not verified"
