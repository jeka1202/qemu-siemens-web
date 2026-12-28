#!/usr/bin/env python3
"""Single-step real C60 FW27 from its documented bootcore address on experimental EBU.

No firmware modifications. The handoff sets the documented EBU windows
and starts PC from 0x800000 via GDB; it is NOT an authentic cold reset.
The fullflash candidate is a logical address dump, not a proven physical
image. The only result is trace/register evidence; no claim of UI boot.
"""
import argparse, hashlib, json, pathlib, subprocess, sys, tempfile, time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP, connect_tcp, port
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from test_w30 import qtest

EXPECTED = "1419d68dbaea4eed68ede4f29a51d12667696a1187a96bb0efd1c5bbf9695c59"
ENTRY = 0x800200
OFFSET = 0x200000

def sha(data):
    return hashlib.sha256(data).hexdigest()

def rsp(sock, command):
    data = command.encode("ascii")
    sock.sendall(b"$" + data + b"#" + f"{sum(data)&255:02x}".encode())
    while True:
        char = sock.recv(1)
        if not char:
            raise EOFError("GDB disconnected")
        if char == b"$":
            break
        if char == b"-":
            raise RuntimeError("GDB rejected packet checksum")
    message = bytearray()
    while True:
        char = sock.recv(1)
        if not char:
            raise EOFError("GDB packet incomplete")
        if char == b"#":
            break
        message.extend(char)
    tail = sock.recv(1) + sock.recv(1)
    if int(tail,16) != (sum(message)&255):
        raise ValueError("GDB packet checksum mismatch")
    sock.sendall(b"+")
    return message.decode("ascii")

def read_mem(t, addr, size):
    return bytes.fromhex(t(f"read 0x{addr:x} 0x{size:x}").split()[1][2:])

def run(binary, board, fullflash):
    original=fullflash.read_bytes()
    if len(original)!=0xe00000 or sha(original)!=EXPECTED:
        raise ValueError("Unexpected C60 FW27 source image; do not guess offsets")
    candidate=b"\xff"*OFFSET+original
    assert len(candidate)==0x1000000
    report={"source_hash":sha(original),"candidate_hash":sha(candidate),
            "logical_offset":hex(OFFSET),"entry":hex(ENTRY),
            "cold_reset":False,"menu_verified":False,"experimental_dpp3_relocation":True,"linear_ebu_hypothesis":True,
            "samples":[]}
    # PMB7850 mask ROM routine at 0x424 tests a JMPS vector at 0x7fffc.
    # Logical service-tool dump omits low memory: locate any flash aliases
    # at the end of each 512 KiB window and show candidate target addresses.
    report["vector_slots"]=[]
    for addr in range(0x7fffc,0x1000000,0x80000):
        d=candidate[addr:addr+4]
        if d[0]==0xfa:
            target=(d[1]<<16) | int.from_bytes(d[2:],"little")
            report["vector_slots"].append({"logical_address":hex(addr),"jmp_target":hex(target),
                                           "target_nonempty":candidate[target:target+4] not in (bytes([255])*4,bytes(4))})
    report["bootcore_relocation_jump"]=hex(0x8000e2)
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        cfg=root/"c60-linear-experimental.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {vid = 0x0089, pid = 0x8856}
pins = {
    CE = "CS_FLASH_1",
    OE = "RD",
    WE = "WR",
    "A[0..22]" = "A[1..23]",
    "DQ[0..15]" = "D[0..15]",
}
""",encoding="utf-8")
        flash=root/"candidate.bin"
        flash.write_bytes(candidate)
        ports=set()
        while len(ports)<3: ports.add(port())
        qp,tp,gp=ports
        debug=root/"guest.log"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-serial","none","-monitor","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
             "-gdb",f"tcp:127.0.0.1:{gp}", "-d","guest_errors,unimp","-D",str(debug)]
        with (root/"process.log").open("w+b") as log:
            p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def writew(addr,v): t(f"writew 0x{addr:x} 0x{v:x}")
                    # Configure CS0 flash; CS1 2 MiB PSRAM at address zero.
                    writew(0xff0c,0xc480)
                    writew(0xfe18,0x0009)
                    writew(0xff14,0xc480)
                    expected=candidate[ENTRY:ENTRY+32]
                    report["entry_data_matches"]=read_mem(t,ENTRY,32)==expected
                    report["entry_code_matches"]=read_mem(t,0x1000000+ENTRY,32)==expected
                    if not (report["entry_data_matches"] and report["entry_code_matches"]):
                        raise RuntimeError("NOR mapping did not expose expected Bootcore")
                    # C166 gdbstub reg16 is a 32-bit little-endian PC.
                    report["gdb_set_pc"]=rsp(gs,"P10="+ENTRY.to_bytes(4,"little").hex())
                    if report["gdb_set_pc"]!="OK":
                        raise RuntimeError("Failed to write PC via GDB")
                    report["initial_registers"]=q.hmp("info registers")
                    report['before_syscon']=t('readw 0xff12')
                    report['clear_loop_end_breakpoint']=rsp(gs,'Z0,800fb6,2')
                    if report['clear_loop_end_breakpoint']=='OK':
                        gs.settimeout(12)
                        report['continue_stop']=rsp(gs,'c')
                        rsp(gs,'z0,800fb6,2')
                        gs.settimeout(4)
                        report['post_clear_regs']=q.hmp('info registers')
                    report['before_low_200_matches']=read_mem(t,0x200,16)==candidate[0x800200:0x800210]
                    # Single-step from actual return; capture transition into trap.
                    import collections, re
                    history = collections.deque(maxlen=64)
                    first = []
                    begin = time.monotonic()
                    gs.setsockopt(__import__("socket").IPPROTO_TCP,__import__("socket").TCP_NODELAY,1)
                    def state():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        if len(raw)<68: raise RuntimeError(f"unexpected GDB register payload: {len(raw)} bytes")
                        word=lambda n:int.from_bytes(raw[36+n*2:38+n*2],"little")
                        return {"pc":hex(int.from_bytes(raw[32:36],"little")),
                                "sp":hex(word(9)), "csp":hex(word(5)),
                                "tfr":hex(word(13)), "psw":hex(word(0)),
                                "r0":hex(int.from_bytes(raw[0:2],"little")),
                                "r4":hex(int.from_bytes(raw[8:10],"little")),
                                "dpp3":hex(word(4)),
                                "r12":hex(int.from_bytes(raw[24:26],"little")),
                                "r15":hex(int.from_bytes(raw[30:32],"little"))}
                    report['native_clear_loops']=[]
                    report['stack_address_changes']=[]
                    last_pair=None
                    for n in range(16384):
                        before=state(); before["step"]=n
                        history.append(before)
                        pair=(before["r0"],before["dpp3"])
                        if pair != last_pair and len(report["stack_address_changes"])<100:
                            report["stack_address_changes"].append(before)
                        last_pair=pair
                        if n<16: first.append(before)
                        pc=int(before["pc"],16)
                        if pc==0x800a70 and "dpp3_trial" not in report:
                            # R0 is a descending software stack in the top logical 16KiB page.
                            # Prior 0x83 mapped to temporary CS1 at 0x200000, but firmware
                            # then moves CS1 to zero. Use an always-present internal SRAM
                            # page 0x13 (0x4c000..0x4ffff) for the diagnostic stack instead.
                            report["dpp3_trial"]={"page":"0x13","before":before,"set":rsp(gs,"P15=1300"),"after":state()}
                            # Native-speed breakpoints bracket actual bootcore-to-RAM handoff.
                            report["handoff_breaks"]=[]
                            for bp in (0x800884,0x8000e2,0x200,0x0):
                                rsp(gs,f"Z0,{bp:x},2")
                            gs.settimeout(5)
                            try:
                                for k in range(5):
                                    stop=rsp(gs,"c"); at=state()
                                    report["handoff_breaks"].append({"stop":stop,"state":at,
                                        "low200_matches":read_mem(t,0x1000200,16)==candidate[0x800200:0x800210],
                                        "low200_nonzero":any(read_mem(t,0x1000200,16)),
                                        "low000_nonzero":any(read_mem(t,0x1000000,16)),
                                        "syscon":t("readw 0xff12"),"addrsel1":t("readw 0xfe18"),
                                        "buscon0":t("readw 0xff0c"),"buscon1":t("readw 0xff14")})
                                    pc=int(at["pc"],16)
                                    if pc<=0x200:
                                        # Read bounded RAM pages, report only counts/hashes, never dump content.
                                        report["ram_page_summary"]=[]
                                        for base in range(0,0x80000,0x1000):
                                            page=read_mem(t,base,0x1000)
                                            report["ram_page_summary"].append({"base":hex(base),"nonzero":sum(b!=0 for b in page),"not_ff":sum(b!=255 for b in page),"sha256":sha(page)})
                                        break
                                    rsp(gs,f"z0,{pc:x},2")
                                    rsp(gs,"s")
                            except TimeoutError:
                                q.call("stop")
                                report["handoff_timeout"]=True
                                report["timeout_regs"]=q.hmp("info registers")
                            gs.settimeout(4)
                            q.call("stop")
                            break
                        if pc < 0x800 and n>0:
                            report["entered_brom"]=before
                            break
                        if pc==0x800fa2 and len(report["native_clear_loops"])<32:
                            assert rsp(gs,"Z0,800fb6,2")=="OK"
                            gs.settimeout(12)
                            stopped=rsp(gs,"c")
                            assert rsp(gs,"z0,800fb6,2")=="OK"
                            gs.settimeout(4)
                            report["native_clear_loops"].append({"before":before,"after":state(),"stop":stopped})
                            continue
                        if int(before["tfr"],16):
                            report["first_trap"]=before
                            break
                        if time.monotonic()-begin > 100:
                            report["time_limit"]=True
                            break
                        stop=rsp(gs,"s")
                        if not stop.startswith(("S","T")):
                            raise RuntimeError("unexpected step stop "+stop)
                    report["first_states"]=first
                    report["samples"]=list(history)
                    for row in report["samples"][-12:]:
                        pc=int(row["pc"],16)
                        if 0x400000<=pc<0x1000000:
                            row["opword"]=candidate[pc:pc+2].hex()
                        elif pc<0x10000:
                            row["opword"]=read_mem(t,0x1000000+pc,2).hex()
                    report["steps"]=n
                    report["last_registers"]=q.hmp("info registers")
                    report["after_low_200_matches"]=read_mem(t,0x200,16)==candidate[0x800200:0x800210]
                    report["after_code_200_matches"]=read_mem(t,0x1000200,16)==candidate[0x800200:0x800210]
                    report["after_syscon"]=t("readw 0xff12")
                    report["tfr_mmio"]=t("readw 0xffac")
                    report["ram_at_200200_matches_bootcore"]=read_mem(t,0x200200,16)==candidate[0x800200:0x800210]
                    report["mem_window"]={"buscon0": t("readw 0xff0c"),"addrsel1":t("readw 0xfe18"),"buscon1":t("readw 0xff14")}
                    q.call("quit")
            except Exception as e:
                report["error"]=repr(e)
            finally:
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                log.seek(0)
                report["process_log_tail"]=log.read()[-3000:].decode(errors="replace")
                if debug.exists():
                    with debug.open("rb") as f:
                        f.seek(max(0,debug.stat().st_size-12000))
                        report["guest_log_tail"]=f.read().decode(errors="replace")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("fullflash",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True)
    a=p.parse_args();r=run(a.qemu,a.board,a.fullflash)
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert r.get("entry_data_matches") and r.get("entry_code_matches") and r.get("samples"),"Firmware execution trace unavailable"
