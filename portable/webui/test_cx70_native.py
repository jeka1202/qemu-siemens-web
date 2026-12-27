from pathlib import Path
import shutil,hashlib,time,struct,re,subprocess,traceback
import server,native_runtime

src=Path(r"D:\ChatGPT\SIEMENS_\PMB887X-LiveFS-WebUI\work\CX70_FW56_recalc_nosim.bin")
assert src.is_file()
orig=server.ORIGINALS/"CX70_FW56_lab.bin"
work=server.UPLOADS/orig.name
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
baseline=sha(src)
if not orig.exists():shutil.copy2(src,orig)
if not work.exists():shutil.copy2(orig,work)
assert sha(orig)==baseline
board=None
try:
    board=native_runtime.detect_board(server.QEMU_EXE,work,server.BOARDS_DIR)
    print("Real model detection:",board,flush=True)
except Exception as e:
    print("Auto detection:",str(e),flush=True)
    board="siemens-cx70.toml"
assert (server.BOARDS_DIR/board).exists()
cmd=native_runtime.build_command(server.QEMU_EXE,work,server.BOARDS_DIR/board,writable=False,
    sim="virtual",startup="ONLINE",operator="00101",serial_backend="webui_tcp",serial_device="",
    serial_host=server.SERIAL_HOST,serial_port=server.SERIAL_PORT,qmp_host=server.QMP_HOST,qmp_port=server.QMP_PORT,headless=True)
cmd.insert(cmd.index("--"),"--dry-run")
p=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=40,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
print("Native launch dry-run:",p.returncode,"GSM object in args:", "gsm-bts" in p.stdout+p.stderr,flush=True)
if p.returncode:
    print("Dry-run error, no boot attempted",flush=True)
    raise SystemExit(1)
try:
    cfg={"flash":server.relpath(work),"board":board,"persistent":True,"writable":False,
        "sim":"virtual","startup":"ONLINE","headless":True,"timing":"precise","operator":"00101",
        "otp0":"","otp1":"","serial_backend":"webui_tcp","gsm":True}
    state=server.EMULATOR.start(cfg)
    print("QMP ready:",state["running"],"board:",state["config"]["board"],flush=True)
    for sec in (20,30):
        time.sleep(sec)
        png=server.EMULATOR.capture_screen()
        f=server.ROOT/f"cx70-gsm-screen-{sec}.png";f.write_bytes(png)
        print("LCD",struct.unpack(">II",png[16:24]),len(png),"bytes",flush=True)
    before=png
    server.EMULATOR.key("center",True);time.sleep(.15);server.EMULATOR.key("center",False);time.sleep(2)
    after=server.EMULATOR.capture_screen();(server.ROOT/"cx70-gsm-key.png").write_bytes(after)
    print("QMP center key LCD changed:",before!=after,flush=True)
    print("USART attached:",server.SERIAL_BRIDGE.wait_connected(timeout=10),flush=True)
    for cmd in ("AT","AT+CREG?","AT+CGREG?","AT+CGATT?"):
        try:
            r=server.PHONE_OBEX._at(cmd,timeout=6)
            matches=re.findall(r"(?:\+C(?:GREG|REG|GATT):[^\r\n]+|(?:^|\r|\n)OK(?:\r|\n|$))",r)
            print(cmd,repr(matches),flush=True)
        except Exception as e:print(cmd,type(e).__name__,str(e)[:120],flush=True)
    try:
        server.PHONE_OBEX.connect()
        root=server.PHONE_OBEX.list("/")
        print("Live OBEX root:",len(root),flush=True)
        if root:
            print("Live OBEX list succeeded (file transfer not verified)",flush=True)
    except Exception as e:
        print("Live OBEX:",type(e).__name__,str(e)[:160],flush=True)
finally:
    server.EMULATOR.stop()
    print("Source original SHA preserved:",sha(src)==baseline,sha(orig)==baseline,flush=True)

