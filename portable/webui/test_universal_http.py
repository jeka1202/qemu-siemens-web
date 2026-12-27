import json
from pathlib import Path
import tempfile
import threading
import urllib.request
from unittest.mock import patch
from types import SimpleNamespace
import uuid
import native_runtime
import server

def req(base,path,data=None):
    headers={"Content-Type":"application/octet-stream"}
    if isinstance(data,dict):
        data=json.dumps(data).encode()
        headers={"Content-Type":"application/json"}
    with urllib.request.urlopen(urllib.request.Request(base+path,data=data,headers=headers),timeout=40) as r:
        return json.load(r)

with tempfile.TemporaryDirectory() as td:
    p=Path(td)
    launcher=p/"pmb887x-emu.exe"; launcher.touch()
    board=p/"siemens-c65.toml";board.touch()
    flash=p/"phone.bin";flash.touch()
    with patch("native_runtime.subprocess.run",return_value=SimpleNamespace(returncode=0,stdout="Detected device: siemens-c65 (Siemens C65)",stderr="")):
        assert native_runtime.detect_board(launcher,flash,p)==board.name
    with patch("native_runtime.subprocess.run",return_value=SimpleNamespace(returncode=1,stdout="",stderr="ambiguous")):
        try:native_runtime.detect_board(launcher,flash,p);raise AssertionError("Accepted ambiguous model")
        except ValueError:pass
    cmd=native_runtime.build_command(launcher,flash,board,writable=True,sim="virtual",startup="ONLINE",operator="00101",
        serial_backend="webui_tcp",serial_device="",serial_host="127.0.0.1",serial_port=4557,
        qmp_host="127.0.0.1",qmp_port=4556,headless=True)
    assert "--rw" in cmd and "--gsm-off" not in cmd and "--flash-otp0" not in cmd
    assert cmd[cmd.index("--serial")+1]=="tcp:127.0.0.1:4557,nodelay=on"
    assert cmd[-3:]==["--","-qmp","tcp:127.0.0.1:4556,server=on,wait=off"]
    print("Native launcher command and detection contract: PASS",flush=True)

# HTTP acceptance against original WebUI handlers, with non-firmware disposable fixture.
http=server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
base=f"http://127.0.0.1:{http.server_port}"
tag="UNIVERSAL-TEST-"+uuid.uuid4().hex[:10]
try:
    conf=req(base,"/api/config")
    assert conf["defaults"]["board"]=="auto"
    assert conf["defaults"]["otp0"]=="" and conf["defaults"]["otp1"]==""
    data=bytes(4*1024*1024)
    f=req(base,"/api/upload/fullflash?name="+tag+".bin",data)
    source=f["id"]; working=server.ROOT/source; orig=server.ORIGINALS/f["name"]
    assert orig.read_bytes()==data and working.read_bytes()==data
    d=req(base,"/api/upload/patch?name="+tag+".vkp",b"00000010: 00 12\n")
    patch_id=d["id"]
    check=req(base,"/api/patch/check",{"source":source,"patch":patch_id})
    assert check["report"]["ok"],check
    r=req(base,"/api/patch/manage",{"source":source,"patch":patch_id,"action":"apply","restart":False})
    assert r["after"]["state"]=="applied" and working.read_bytes()[16]==0x12
    assert orig.read_bytes()==data
    r=req(base,"/api/patch/manage",{"source":source,"patch":patch_id,"action":"revert","restart":False})
    assert r["after"]["state"]=="not_applied" and working.read_bytes()==data and orig.read_bytes()==data
    print("HTTP upload + VKP check/apply/revert and original preservation: PASS",flush=True)
finally:
    http.shutdown();http.server_close()

