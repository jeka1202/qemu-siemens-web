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


def keypad_path(q):
    queue=["/machine"]
    for _ in range(500):
        if not queue: break
        path=queue.pop(0)
        for item in q.call("qom-list",{"path":path}):
            kind=item.get("type","")
            if not kind.startswith("child<"):continue
            child=path.rstrip("/")+"/"+item["name"]
            if kind=="child<pmb7850-keypad>":return child
            queue.append(child)
    raise RuntimeError("PMB7850 keypad QOM object not found")

def run(binary, board, fullflash, service, direct, frames, otp1=None):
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
    assert candidate[0x7fffc:0x80000]==bytes([255])*4, "Unexpected existing vector; do not overwrite"
    # Diagnostic-only missing vector: mask ROM requires a far-jump opcode at 7FFFC.
    # Target the original confirmed vendor vector 7FFF0, not substitute firmware code.
    candidate[0x7fffc:0x80000]=bytes.fromhex("fa07f0ff")
    candidate=bytes(candidate)
    assert len(candidate)==0x1000000
    report={"source_hash":sha(original),"candidate_hash":sha(candidate),
            "logical_offset":hex(OFFSET),"entry":hex(ENTRY),"temporary_vector":"0x7fffc -> 0x7fff0",
            "cold_reset":False,"diagnostic_reconstructed_missing_vector":True,"model":"C60 FW27 experimental documented AMD LV128ML variant, diagnostic initial handoff","service_hash":sha(vendor),"matched_programmed_bytes":matched,"menu_verified":False,"linear_ebu_hypothesis":True,
            "samples":[],"screen_verified":False,"frames":[]}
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
        if otp1 is not None:
            assert len(otp1)==256
            board_text=cfg.read_text(encoding="utf-8")
            cfg.write_text(board_text.replace("c166-byte-writes = true}","c166-byte-writes = true, otp1-data = \""+otp1.hex()+"\"}"),encoding="utf-8")
            report["private_otp_sidecar"]=True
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
             "-gdb",f"tcp:127.0.0.1:{gp}", "-d","int,guest_errors,unimp","-D",str(debug),"-debug-channels","io=pmb7850-port,pmb7850-rtc,pmb7850-mailbox,pmb7850-ssc,log=pmb7850-mailbox,cfi-flash,d0950,s1d15g14,time=on","-qtest-log","NUL"]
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
                    path=keypad_path(q)
                    q.call("qom-set",{"path":path,"property":"power-key","value":True})
                    report["power_key_pressed"]=q.call("qom-get",{"path":path,"property":"power-key"})
                    q.call("cont");time.sleep(.025);q.call("stop")
                    report["post_brom_registers"]=q.hmp("info registers")
                    report["entry_data_matches"]=read_mem(t,ENTRY,4)==expected
                    report["entry_code_matches"]=read_mem(t,0x1000000+ENTRY,4)==expected
                    assert report["entry_data_matches"] and report["entry_code_matches"]
                    # ROM should now execute its actual timer/boot path and the reconstructed
                    # missing jump, instead of a manual PC handoff or guest register mutation.
                    report["rom_path_only"]=True
                    report["gdb_detach"]=rsp(gs,"D")
                    q.call("cont")
                    total_delay=0
                    for delay in (0.025,0.05,0.05,0.1,0.1,0.1,0.1,0.1,0.1,0.1,0.2,0.2,0.4,0.5,1.0,2.0,4.0,8.0):
                        time.sleep(delay)
                        total_delay+=delay
                        q.call("stop")
                        if total_delay>=0.55 and "power_key_released" not in report:
                            q.call("qom-set",{"path":path,"property":"power-key","value":False})
                            report["power_key_released"]=True
                        import re
                        registers=q.hmp("info registers")
                        sp=int(re.search(r"\bSP=([0-9a-f]+)",registers,re.I).group(1),16)
                        report["samples"].append({"delay_s":delay,"registers":registers,"cc7":t("readw 0xfe8e"),"stack":read_mem(t,sp,24).hex(),
                          "mailbox":t("readw 0xe806"),"mailbox_busy":t("readw 0xef3e"),"mailbox_select":t("readw 0xef3a"),"rtc_con":t("readw 0xf1cc"),"rtc_clc":t("readw 0xf0c8"),"rtc_t14":t("readw 0xf0d2"),"rtc_l":t("readw 0xf0d4"),"rtc_h":t("readw 0xf0d6"),"p3":t("readw 0xffc4"),"p7":t("readw 0xffd0"),"p8":t("readw 0xffd4"),"syscon":t("readw 0xff12"),"irq41":t("readw 0xff9a"),
                          "status":q.call("query-status"),"vector_match":read_mem(t,ENTRY,4)==expected,
                          "buscon0":t("readw 0xff0c"),"buscon1":t("readw 0xff14")})
                        # Actual guest only: inspect QEMU's real graphic console.
                        # No injected pixels, no synthetic test image in this run.
                        try:
                            probe=root/"frame.ppm"
                            q.call("screendump",{"filename":str(probe),"format":"ppm"})
                            hdr=probe.read_bytes().split(b"\n",3)
                            w,h=map(int,hdr[1].split())
                            colors=len(set(hdr[3][i:i+3] for i in range(0,len(hdr[3]),3)))
                            frame={"sample":len(report["samples"]),"size":[w,h],"distinct_colors":colors}
                            if w==101 and h==80 and colors>1:
                                frames.mkdir(parents=True,exist_ok=True)
                                png=frames/f"guest-{len(report['samples']):02}.png"
                                q.call("screendump",{"filename":str(png.resolve()),"format":"png"})
                                frame["file"]=png.name
                                report["screen_verified"]=True
                            report["frames"].append(frame)
                        except Exception as screen_error:
                            report["frames"].append({"error":repr(screen_error)})
                        q.call("cont")
                    q.call("stop")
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
                if otp1 is not None:
                    report["process_log_tail"]=report["process_log_tail"].replace(otp1.hex(),"[redacted]").replace(otp1.hex().upper(),"[redacted]")
                if debug.exists():
                    report["guest_log_bytes"]=debug.stat().st_size
                    first_traps=[];first_interrupts=[];first_missing=[];recent=[];nor_modes=[];pmic_events=[];mailbox_events=[];lcd_events=[]
                    from collections import deque
                    recent=deque(maxlen=80)
                    with debug.open("r",encoding="utf-8",errors="replace") as f:
                        for line in f:
                            line=line.strip()
                            if "c166: trap" in line and len(first_traps)<12: first_traps.append(line[:500])
                            if "c166: interrupt" in line and len(first_interrupts)<12: first_interrupts.append(line[:500])
                            if ("unimplemented" in line.lower() or "unknown" in line.lower()) and len(first_missing)<40: first_missing.append(line[:500])
                            if "[FLASH0]" in line and len(nor_modes)<80 and ("mode" in line or "command" in line or "autoselect" in line):nor_modes.append(line[:500])
                            if ("power-off" in line or "watchdog edge" in line) and len(pmic_events)<10:pmic_events.append(line[:500])
                            if "mailbox" in line and len(mailbox_events)<320 and ("unimplemented" in line or "completion" in line or "startup mailbox" in line or ("WRITE" in line and ("_COMMAND" in line or "_PULSE" in line))):mailbox_events.append(line[:500])
                            if "LCD0" in line and len(lcd_events)<160 and ("cd=1" in line or "reset:" in line or "addr" in line):lcd_events.append(line[:500])
                            recent.append(line[:500])
                    report["lcd_events"]=lcd_events
                    report["mailbox_events"]=mailbox_events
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
    p.add_argument("--frames",type=pathlib.Path,required=True)
    p.add_argument("--main-vector-trial",action="store_true")
    a=p.parse_args()
    r=[run(a.qemu,a.board,a.fullflash,a.service,True,a.frames)]
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x.get("samples") and x.get("rom_path_only") for x in r),"C60 CC7 branch diagnostic unavailable"
