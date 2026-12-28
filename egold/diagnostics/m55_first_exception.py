#!/usr/bin/env python3
"""Diagnostic entry handoff of M55 full logical dump on experimental C60/PMB7850 map.
No firmware modification; exact M55 board wiring and chip are unverified.
Diagnostic only; no claim of successful handset boot.
"""
import argparse, hashlib, json, pathlib, subprocess, sys, tempfile, time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP, connect_tcp, port
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from test_w30 import qtest

EXPECTED = "d274a6cb85651e5ad846a157bc6c18373f0f2db784c88a0b11e59f563975b26d"
ENTRY = 0x800
OFFSET = 0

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
    if len(original)!=0x1000000 or sha(original)!=EXPECTED:
        raise ValueError("Unexpected M55 FW91 source image; do not guess offsets")
    candidate=b"\xff"*OFFSET+original
    assert len(candidate)==0x1000000
    report={"source_hash":sha(original),"candidate_hash":sha(candidate),
            "logical_offset":hex(OFFSET),"entry":hex(ENTRY),
            "cold_reset":False,"model":"M55 FW91 on speculative C60 PMB7850 bus","menu_verified":False,"linear_ebu_hypothesis":True,
            "samples":[]}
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
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}", "-d","guest_errors,unimp","-D",str(debug)]
        with (root/"process.log").open("w+b") as log:
            p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def writew(addr,v): t(f"writew 0x{addr:x} 0x{v:x}")
                    # Let actual BROM configure the external bus before manual handoff to the original vector.
                    report["initial_registers"]=q.hmp("info registers")
                    expected=candidate[ENTRY:ENTRY+4]
                    report["reset_vector_target"]=hex((candidate[1]<<16)|int.from_bytes(candidate[2:4],"little"))
                    q.call("cont")
                    time.sleep(.025)
                    q.call("stop")
                    report["post_brom_registers"]=q.hmp("info registers")
                    report["entry_data_matches"]=read_mem(t,ENTRY,4)==expected
                    report["entry_code_matches"]=read_mem(t,0x1000000+ENTRY,4)==expected
                    if not (report["entry_data_matches"] and report["entry_code_matches"]): raise RuntimeError("M55 vector not mapped")
                    report["gdb_set_pc"]=rsp(gs,"P10="+ENTRY.to_bytes(4,"little").hex())
                    import collections
                    gs.setsockopt(__import__("socket").IPPROTO_TCP,__import__("socket").TCP_NODELAY,1)
                    history=collections.deque(maxlen=64)
                    initial=[]
                    begin=time.monotonic()
                    for n in range(8192):
                        raw=bytes.fromhex(rsp(gs,"g"))
                        pc=int.from_bytes(raw[32:36],"little")
                        word=lambda n:int.from_bytes(raw[36+n*2:38+n*2],"little")
                        row={"step":n,"pc":hex(pc),"sp":hex(word(9)),"tfr":hex(word(13)),
                             "r0":hex(int.from_bytes(raw[0:2],"little")),
                             "r1":hex(int.from_bytes(raw[2:4],"little")),
                             "r2":hex(int.from_bytes(raw[4:6],"little")),
                             "r3":hex(int.from_bytes(raw[6:8],"little"))}
                        history.append(row)
                        if n<24:initial.append(row)
                        if pc==0x130 and "low_flash_call" not in report:
                            report["low_flash_call"]={"pc":hex(pc),"syscon":t("readw 0xff12"),"matches_flash":read_mem(t,0x1000130,8)==candidate[0x130:0x138]}
                        if word(13) and n>0:
                            report["first_exception"]=row
                            break
                        if n>0 and pc==0x8a6:
                            # Native run until the observed busy loop finishes.
                            for bp in (0x8ac,0x8ae,0x8b0):
                                rsp(gs,f"Z0,{bp:x},2")
                            gs.settimeout(6)
                            try: report["loop_exit_stop"]=rsp(gs,"c")
                            except TimeoutError:
                                q.call("stop");report["loop_exit_timeout"]=True;break
                            finally:
                                gs.settimeout(4)
                                for bp in (0x8ac,0x8ae,0x8b0):
                                    rsp(gs,f"z0,{bp:x},2")
                            continue
                        if time.monotonic()-begin>90:break
                        stop=rsp(gs,"s")
                        if not stop.startswith(("S","T")):raise RuntimeError(stop)
                    report["initial_steps"]=initial
                    report["samples"]=list(history)
                    report["last_regs"]=q.hmp("info registers")
                    report["syscon"]=t("readw 0xff12")
                    report["last_ebu"]={hex(a):t(f"readw 0x{a:x}") for a in (0xfe18,0xfe1a,0xfe1c,0xfe1e,0xff0c,0xff14,0xff16,0xff18,0xff1a)}
                    report["steps"]=n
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
    assert r.get("samples"),"M55 cold reset trace unavailable"
