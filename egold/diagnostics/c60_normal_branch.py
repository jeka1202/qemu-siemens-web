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

EXPECTED = "1419d68dbaea4eed68ede4f29a51d12667696a1187a96bb0efd1c5bbf9695c59"
SERVICE = "fb2a03c7249f42a965137185c0192df8402e2954c303c31829b98cf92948e618"
ENTRY = 0x7f200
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

def run(binary, board, fullflash, service, direct):
    original=fullflash.read_bytes()
    if len(original)!=0xe00000 or sha(original)!=EXPECTED:
        raise ValueError("Unexpected C60 FW27 source image; do not guess offsets")
    candidate=bytearray(bytes([255])*OFFSET+original)
    vendor=service.read_bytes()
    if len(vendor)!=0x1000000 or sha(vendor)!=SERVICE: raise ValueError("Unexpected C60 FW27 service image")
    matched=sum(x!=255 and x==y for x,y in zip(vendor[OFFSET:],candidate[OFFSET:]))
    programmed=sum(x!=255 for x in vendor[OFFSET:])
    assert matched==programmed==7290208, "Service update and raw dump do not match"
    # Only the precisely identified original low sector omitted from raw logical dump.
    candidate[0x70000:0x80000]=vendor[0x70000:0x80000]
    candidate=bytes(candidate)
    assert len(candidate)==0x1000000
    report={"source_hash":sha(original),"candidate_hash":sha(candidate),
            "logical_offset":hex(OFFSET),"entry":hex(ENTRY),
            "cold_reset":not direct,"model":"C60 FW27 normal branch experiment (CC7/F13C not modelled)","service_hash":sha(vendor),"matched_programmed_bytes":matched,"menu_verified":False,"linear_ebu_hypothesis":True,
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
             "-gdb",f"tcp:127.0.0.1:{gp}", "-d","int,guest_errors,unimp","-debug-channels","io=c166s-wdt,c166-ebu,c166-scu,time=on","-D",str(debug)]
        with (root/"process.log").open("w+b") as log:
            p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
            try:
                with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def writew(addr,v): t(f"writew 0x{addr:x} 0x{v:x}")
                    # Let actual BROM configure the external bus before manual handoff to the original vector.
                    report["initial_registers"]=q.hmp("info registers")
                    expected=candidate[ENTRY:ENTRY+4]
                    report["service_vector_target"]=hex((candidate[0x7fff1]<<16)|int.from_bytes(candidate[0x7fff2:0x7fff4],"little"))
                    report["service_main_branch"]=hex((candidate[0x7f253]<<16)|int.from_bytes(candidate[0x7f254:0x7f256],"little"))
                    if direct:
                        q.call("cont")
                        time.sleep(.025)
                        q.call("stop")
                        report["post_brom_registers"]=q.hmp("info registers")
                        report["entry_data_matches"]=read_mem(t,ENTRY,4)==expected
                        report["entry_code_matches"]=read_mem(t,0x1000000+ENTRY,4)==expected
                        if not (report["entry_data_matches"] and report["entry_code_matches"]): raise RuntimeError("M55 vector not mapped")
                        report["gdb_set_pc"]=rsp(gs,"P10="+ENTRY.to_bytes(4,"little").hex())
                        # Execute the actual DISWDT opcode at 7F200, first instruction
                        # of vendor service boot code, then choose its existing normal
                        # branch target 7F222 because CAPCOM1 CC7 / F13C are unmodelled.
                        assert report["gdb_set_pc"]=="OK"
                        report["real_diswdt_step"]=rsp(gs,"s")
                        report["after_diswdt_regs"]=q.hmp("info registers")
                        assert "pc=07f204" in report["after_diswdt_regs"].lower()
                        report["choose_existing_normal_branch"]=rsp(gs,"P10="+(0x7f222).to_bytes(4,"little").hex())
                    report["gdb_detach"]=rsp(gs,"D")
                    q.call("cont")
                    for delay in (0.005,0.02,0.08,0.25,0.65,1.0,2.0):
                        time.sleep(delay)
                        q.call("stop")
                        report["samples"].append({"delay_s":delay,"registers":q.hmp("info registers"),
                          "status":q.call("query-status"),"vector_match":read_mem(t,ENTRY,4)==expected,
                          "wdtcon":t("readw 0xffae"),"syscon":t("readw 0xff12"),
                          "buscon0":t("readw 0xff0c"),"buscon1":t("readw 0xff14")})
                        q.call("cont")
                    q.call("stop")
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
                    lines=debug.read_text(errors="replace").splitlines()
                    report["first_traps"]=[line[:300] for line in lines if "c166: trap " in line][:20]
                    report["first_interrupts"]=[line[:300] for line in lines if "c166: interrupt " in line][:20]
                    report["ebu_writes"]=[line[:300] for line in lines if "[c166-ebu]" in line and "WRITE" in line][-80:]
                    report["wdt_writes"]=[line[:300] for line in lines if "wdt" in line.lower() and "WRITE" in line][-40:]
                    report["first_flash_unimp"]=[line[:250] for line in lines if "[FLASH0]: unimp" in line][:10]
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("fullflash",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True)
    p.add_argument("--service",type=pathlib.Path,required=True)
    p.add_argument("--main-vector-trial",action="store_true")
    a=p.parse_args()
    if a.main_vector_trial:
        ENTRY=0x7f200 # real vendor boot routine DISWDT + existing normal branch
        r=[run(a.qemu,a.board,a.fullflash,a.service,True)]
    else:
        r=[run(a.qemu,a.board,a.fullflash,a.service,direct) for direct in (False,True)]
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x.get("samples") for x in r),"C60 service-sector diagnostic unavailable"
