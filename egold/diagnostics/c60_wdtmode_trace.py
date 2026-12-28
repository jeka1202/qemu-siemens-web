#!/usr/bin/env python3
"""C60 original firmware startup via CC7 diagnostic handoff, with earliest traps and host exit status."""
import argparse, hashlib, json, pathlib, subprocess, sys, tempfile, time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP, connect_tcp, port
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"nor"))
from test_w30 import qtest

EXPECTED = "1419d68dbaea4eed68ede4f29a51d12667696a1187a96bb0efd1c5bbf9695c59"
SERVICE = "fb2a03c7249f42a965137185c0192df8402e2954c303c31829b98cf92948e618"
ENTRY = 0x7fff0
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
            "cold_reset":not direct,"model":"C60 FW27 experimental documented AMD LV128ML variant, diagnostic initial handoff","service_hash":sha(vendor),"matched_programmed_bytes":matched,"menu_verified":False,"linear_ebu_hypothesis":True,
            "samples":[]}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        cfg=root/"c60-linear-experimental.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200, c166-byte-writes = true}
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
             "-gdb",f"tcp:127.0.0.1:{gp}", "-d","int,guest_errors,unimp","-D",str(debug),"-debug-channels","log=cfi-flash,d0950,s1d15g14,pmb7850-mailbox,io=pmb7850-port,pmb7850-ssc,pmb7850-mailbox,time=on","-qtest-log","NUL"]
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
                    # Confirm CC7 register read/write and reset independently before running firmware.
                    report["cc7_reset"]=t("readw 0xfe8e")
                    t("writew 0xfe8e 0x1234")
                    report["cc7_write_echo"]=t("readw 0xfe8e")
                    assert int(report["cc7_reset"].split()[1],16)==0
                    assert int(report["cc7_write_echo"].split()[1],16)==0x1234
                    q.call("system_reset")
                    report["cc7_after_reset"]=t("readw 0xfe8e")
                    assert int(report["cc7_after_reset"].split()[1],16)==0
                    from openc166 import sim
                    def dis(addr, count):
                        # Disassemble code-space, not potentially different physical data-space.
                        data=read_mem(t,0x1000000+addr,count*4)
                        return [{"addr":hex(ins.address),"op":ins.text,"target":str(ins.target)} for ins in sim.disassemble(data,addr,count=count,names=False)]
                    report["rom_reset_disassembly"]=dis(0,48)
                    report["rom_316_disassembly"]=dis(0x300,145)
                    report["rom_exit_disassembly"]=dis(0x3f6,85)
                    report["reset_wdtcon"]=t("readw 0xffae")
                    report["rom_boot_flags_inputs"]=[]
                    for _ in range(300):
                        raw=bytes.fromhex(rsp(gs,"g"))
                        at=int.from_bytes(raw[32:36],"little")
                        if _<45 or at in range(0x300,0x350):
                            report["rom_boot_flags_inputs"].append({"pc":hex(at),"op":dis(at,1),"r0":raw[:2].hex(),"F13C":t("readw 0xf13c"),"cc7":t("readw 0xfe8e")})
                        if at==0x34e:break
                        rsp(gs,"s")
                    q.call("cont");time.sleep(.025);q.call("stop")
                    report["post_brom_registers"]=q.hmp("info registers")
                    report["entry_data_matches"]=read_mem(t,ENTRY,4)==expected
                    report["entry_code_matches"]=read_mem(t,0x1000000+ENTRY,4)==expected
                    assert report["entry_data_matches"] and report["entry_code_matches"]
                    # First real entry: let vendor code write CC7, and observe branch into mask ROM.
                    report["gdb_set_pc"]=rsp(gs,"P10="+ENTRY.to_bytes(4,"little").hex())
                    def pc():
                        return int.from_bytes(bytes.fromhex(rsp(gs,"g"))[32:36],"little")
                    report["first_path"]=[]
                    for _ in range(32):
                        at=pc();report["first_path"].append(hex(at))
                        if at in (0x316,0x7f222):break
                        rsp(gs,"s")
                    report["cc7_after_vendor_write"]=t("readw 0xfe8e")
                    assert int(report["cc7_after_vendor_write"].split()[1],16)&1
                    # Reenter the genuine flash vector without changing registers; the missing
                    # 7FFFC reset vector prevents claiming normal BROM-to-flash handoff.
                    report["reentry_set_pc"]=rsp(gs,"P10="+ENTRY.to_bytes(4,"little").hex())
                    report["second_path"]=[]
                    for _ in range(32):
                        at=pc();report["second_path"].append(hex(at))
                        if at in (0x316,0x7f222):break
                        rsp(gs,"s")
                    report["vendor_sector_disassembly"]=dis(0x7f200,100)
                    report["vendor_entry_disassembly"]=dis(0x4001c0,50)
                    report["normal_branch_selected_by_firmware"]=pc()==0x7f222
                    assert report["normal_branch_selected_by_firmware"]
                    import re
                    gs.settimeout(10)
                    # Watch actual writes to WDOG/port P4, not firmware changes.
                    report["initial_boot_flags"]=read_mem(t,0xf600,16).hex()
                    addresses=("f606","f600","ffae")
                    for addr in addresses:
                        assert rsp(gs,f"Z2,{addr},2")=="OK"
                    for index in range(80):
                        stop=rsp(gs,"c")
                        at=pc()
                        reg=q.hmp("info registers")
                        sp=int(re.search(r"\bSP=([0-9a-f]+)",reg,re.I).group(1),16)
                        report["samples"].append({"stop":stop,"pc":hex(at),"registers":reg,
                            "stack":read_mem(t,sp,24).hex(),"code":read_mem(t,0x1000000+at,8).hex(),
                            "boot_flags":read_mem(t,0xf600,16).hex(),"wdtcon":t("readw 0xffae"),"p4":t("readw 0xffc8"),"cc7":t("readw 0xfe8e"),
                            "e806":t("readw 0xe806"),"ef3e":t("readw 0xef3e")})
                        if not stop.startswith("T"):break
                        for addr in addresses:
                            assert rsp(gs,f"z2,{addr},2")=="OK"
                        rsp(gs,"s")
                        report["samples"][-1]["boot_flags_after"]=read_mem(t,0xf600,16).hex()
                        report["samples"][-1]["p4_after"]=t("readw 0xffc8")
                        for addr in addresses:
                            assert rsp(gs,f"Z2,{addr},2")=="OK"
                    for addr in addresses:rsp(gs,f"z2,{addr},2")
                    q.call("quit")
            except Exception as e:
                report["error"]=repr(e)
            finally:
                report["host_exit_before_cleanup"]=p.poll()
                if p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait()
                log.seek(0)
                report["process_log_tail"]=log.read()[-3000:].decode(errors="replace")
                if debug.exists():
                    report["guest_log_bytes"]=debug.stat().st_size
                    first_traps=[];first_interrupts=[];first_missing=[];recent=[];nor_modes=[];pmic_events=[]
                    from collections import deque
                    recent=deque(maxlen=40)
                    with debug.open("r",encoding="utf-8",errors="replace") as f:
                        for line in f:
                            line=line.strip()
                            if "c166: trap" in line and len(first_traps)<12: first_traps.append(line[:500])
                            if "c166: interrupt" in line and len(first_interrupts)<12: first_interrupts.append(line[:500])
                            if ("unimplemented" in line.lower() or "unknown" in line.lower()) and len(first_missing)<40: first_missing.append(line[:500])
                            if "[FLASH0]" in line and len(nor_modes)<80 and ("mode" in line or "command" in line or "autoselect" in line):nor_modes.append(line[:500])
                            if "[PMIC]" in line and len(pmic_events)<50:pmic_events.append(line[:500])
                            recent.append(line[:500])
                    report["nor_modes"]=nor_modes
                    report["pmic_events"]=pmic_events
                    report["first_traps"]=first_traps
                    report["first_interrupts"]=first_interrupts
                    report["first_missing"]=first_missing
                    report["guest_log_tail"]=list(recent)
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("fullflash",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True)
    p.add_argument("--service",type=pathlib.Path,required=True)
    p.add_argument("--main-vector-trial",action="store_true")
    a=p.parse_args()
    r=[run(a.qemu,a.board,a.fullflash,a.service,True)]
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x.get("rom_reset_disassembly") and x.get("normal_branch_selected_by_firmware") for x in r),"C60 ROM diagnostic unavailable"
