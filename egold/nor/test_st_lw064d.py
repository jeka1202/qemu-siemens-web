#!/usr/bin/env python3
"""Windows native QEMU / ST M58LW064D 8 MiB diagnostic.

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

def verify(binary, board, ordinary, observe_upper):
    mib=8;pid=0x0017;wide_commands=pcl_gate=protection_fixture=ordinary_buffer_fixture=False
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
props = {{ vid = 0x0020, pid = 0x{pid:04x}{gate_prop} }}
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
        env["EGOLD_ST_LW064D_ORDINARY"]="1" if ordinary else "0"
        env["EGOLD_ST_SHUTDOWN_OBSERVE"]="1" if observe_upper else "0"
        if observe_upper:cmd+=["-d","guest_errors","-D",str(category_log)]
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
                    writew(base,0x90)
                    report["exact_st_signature"]=[readw(base),readw(base+2)]==[0x20,0x17]
                    writew(base,0xff)
                    writew(base+0xaa,0x98)
                    report["exact_common_query"]=[readw(base+2*n) for n in range(0x10,0x31)]==list(
                        b"QRY"+bytes.fromhex("01 00 31 00 00 00 00 00 27 36 00 00 04 08 0A 00 04 04 04 00")
                        +bytes([23,2,0,5,0,1,63,0,0,2]))
                    report["exact_extended_query"]=[readw(base+2*n) for n in range(0x31,0x46)]==list(
                        b"PRI11"+bytes.fromhex("CE 00 00 00 01 01 00 33 00 01 80 00 03 03 03 00"))
                    writew(base,0xff)
                    report["ordinary_array_restored"]=[readw(base+0x100),readw(base+0x102)]==[0x1234,0x5678]
                    if ordinary:
                        addr=base+0x200
                        # N=16 would request seventeen words, illegal in x16.
                        writew(addr,0xe8)
                        writew(addr,16)
                        assert readw(addr)&0xb0==0xb0
                        writew(addr,0x50);writew(addr,0xff)
                        assert readw(addr)==0xffff
                        report["oversize_buffer_rejected"]=True

                        # Two words crossing an aligned 32-byte buffer.
                        writew(addr,0xe8);writew(addr,1)
                        writew(addr+30,0x1234);writew(addr+32,0x5678)
                        assert readw(addr)&0xb0==0xb0
                        writew(addr,0x50);writew(addr,0xff)
                        assert readw(addr+30)==0xffff and readw(addr+32)==0xffff
                        report["cross_page_buffer_rejected"]=True

                        # Sparse valid writes inside the same aligned page:
                        # the setup address can be anywhere in the block.
                        writew(addr,0xe8);writew(addr,1)
                        writew(addr+4,0x1357);writew(addr+30,0x2468)
                        writew(addr,0xd0)
                        prior=readw(addr)
                        assert not prior&0x80
                        writew(addr,0xff)
                        assert readw(base+0x100)==prior and prior!=0x1234
                        report["busy_array_ignored"]=True
                        q.call("cont");time.sleep(.04);q.call("stop")
                        assert readw(addr)&0xb0==0x80
                        writew(addr,0xff)
                        assert readw(addr+4)==0x1357 and readw(addr+30)==0x2468
                        report["same_page_sparse_program_verified"]=True
                    if observe_upper:
                        addr=base+0x300
                        # Only independently generated dummy memory.
                        writew(addr,0xa570) # idle read/status command class
                        writew(addr,0xa5e8) # ordinary program setup class
                        writew(addr,0xe8);writew(addr,0);writew(addr,0x1357)
                        writew(addr,0xa5d0) # confirmation phase
                        readw(addr) # synthetic sequence error status class
                        writew(addr,0x50);writew(addr,0xff)
                        writew(addr,0xe8);writew(addr,0);writew(addr,0x1357);writew(addr,0xd0)
                        writew(addr,0xa5ff) # busy read command class
                        writew(addr,0x70);readw(addr)
                        q.call("cont");time.sleep(.04);q.call("stop")
                        readw(addr)
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        if observe_upper:
            cats=[int(m[1]) for line in category_log.read_text(errors="replace").splitlines() if (m:=re.fullmatch(r"egold-st-command-phase category=([1-4])",line))]
            report["exact_upper_observer_categories"]=cats==[1,3,4,2]
            assert report["exact_upper_observer_categories"]
            counters={int(m[1]) for line in category_log.read_text(errors="replace").splitlines() if (m:=re.fullmatch(r"egold-nor-query-class category=([0-6]) count=\d+",line))}
            report["all_public_query_status_classes_verified"]=counters==set(range(7))
            assert report["all_public_query_status_classes_verified"]
        report["original_synthetic_backing_unchanged"]=flash.read_bytes()==image
    print(json.dumps(report,indent=2))
    assert all(report[key] for key in ("exact_st_signature","exact_common_query","exact_extended_query","ordinary_array_restored","original_synthetic_backing_unchanged"))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--ordinary",action="store_true")
    p.add_argument("--observe-upper",action="store_true")
    a=p.parse_args();verify(a.qemu,a.board,a.ordinary,a.observe_upper)
