import json, hashlib, urllib.request, urllib.parse, sys
from pathlib import Path
from ballet_service import start
ROOT=Path(__file__).resolve().parent.parent
KIT=ROOT/"work"/"BalletMini-CX70-FW56-kit"
BASE="http://127.0.0.1:8876/api/"
def request(path,body=None,query=None,raw=False):
    url=BASE+path+("?" + urllib.parse.urlencode(query) if query else "")
    if isinstance(body,dict):
        body=json.dumps(body).encode()
        hdr={"Content-Type":"application/json"}
    else: hdr={"Content-Type":"application/octet-stream"}
    with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=hdr),timeout=60) as r:
        data=r.read()
    if raw:return data
    obj=json.loads(data)
    if not obj.get("ok"):raise RuntimeError(obj.get("error","WebUI error"))
    return obj
def verify_phone():
    status=request("status")
    config=status.get("config") or {}
    if not status.get("running") or config.get("board")!="siemens-cx70.toml":
        raise RuntimeError("Start the CX70 before installing.")
    if Path(config.get("source_flash","")).name.lower() not in {"cx70_fw56_lab.bin","cx70_fw56_balletmini.bin"}:
        raise RuntimeError("This installer is specifically for the verified CX70 FW56 lab image.")
    if not config.get("persistent"):raise RuntimeError("Use a persistent phone profile.")
    return status["pid"]
def listing(path):
    d=request("files/phone/list",{"drive":"0","path":path})
    drive=next((x for x in d.get("drives",[]) if x["id"]=="0"),{})
    if not drive.get("available") or drive.get("transport") not in {"livefs","obex"}:
        raise RuntimeError("No live writable phone filesystem.")
    return {x["name"].casefold():x for x in d["items"]}
def main():
    if not start():raise RuntimeError("Ballet server unavailable")
    pid=verify_phone()
    manifest=json.loads((KIT/"manifest.json").read_text())
    src=KIT/"phone-files"
    for rel,meta in manifest["files"].items():
        data=(src/rel).read_bytes()
        assert len(data)==meta["bytes"] and hashlib.sha256(data).hexdigest()==meta["sha256"],rel
    try:
        root=listing("")
    except Exception:
        print("Native FS unavailable; connecting using automatic OBEX.",flush=True)
        request("files/obex/connect",{"transport":"auto"})
        root=listing("")
    if "zbin" not in root:print("Creating missing ZBin on confirmed Data drive 0.",flush=True)
    # Preflight existing files. Never overwrite anything, including loader configuration.
    cache={"":root}
    def dirs(path):
        if path not in cache:
            parent,name=path.rsplit("/",1) if "/" in path else ("",path)
            existing=dirs(parent)
            if existing is None or name.casefold() not in existing:cache[path]=None
            elif existing[name.casefold()].get("type")!="dir":raise RuntimeError("Path is not a directory: "+path)
            else:cache[path]=listing(path)
        return cache[path]
    conflicts=[]; pending=[]; unverified=[]
    for rel in manifest["files"]:
        parent,name=rel.rsplit("/",1)
        entries=dirs(parent)
        if entries is not None and name.casefold() in entries:
            item=entries[name.casefold()]
            if item.get("type")!="file":conflicts.append(rel);continue
            if "--resume-elf-size" in sys.argv and rel in {"ZBin/BalletMini/BalletMini.elf","ZBin/BalletMini/StartPage.oms","ZBin/Daemons/GprsD.elf","ZBin/BalletMini/keys.txt","ZBin/BalletMini/lang.txt","ZBin/BalletMini/templates.txt","ZBin/BalletMini/AuthCode"} and item.get("size")==manifest["files"][rel]["bytes"]:
                print("Previously uploaded; size verified:",rel,flush=True);unverified.append(rel);continue
            try: old=request("files/phone/download",query={"drive":"0","path":rel},raw=True)
            except Exception:
                if "--resume-elf-size" in sys.argv and rel=="ZBin/BalletMini/BalletMini.elf" and item.get("size")==manifest["files"][rel]["bytes"]:
                    print("Previously uploaded ELF: size confirmed; read-back unavailable",flush=True)
                    unverified.append(rel);continue
                raise
            if old!=(src/rel).read_bytes():
                if rel in {"ZBin/BalletMini/AuthCode","ZBin/BalletMini/UrlCache/history.txt","ZBin/Daemons/GprsD.elf"}:
                    print("Preserving existing:",rel,flush=True)
                else:conflicts.append(rel)
        else:pending.append(rel)
    if conflicts:raise RuntimeError("Existing different files preserved: "+", ".join(conflicts))
    print("Preflight OK; %d new files."%len(pending),flush=True)
    if "--check" in sys.argv:return
    assert verify_phone()==pid,"Phone session changed"
    all_dirs=sorted((p.relative_to(src).as_posix() for p in src.rglob("*") if p.is_dir()),key=lambda x:(x.count("/"),x))
    for path in all_dirs:
        parent,name=path.rsplit("/",1) if "/" in path else ("",path)
        if name.casefold() not in listing(parent):
            request("files/phone/mkdir",{"drive":"0","path":path})
            print("Created",path,flush=True)
    for rel in pending:
        assert verify_phone()==pid,"Phone session changed"
        parent,name=rel.rsplit("/",1)
        if name.casefold() in listing(parent):raise RuntimeError("File appeared during install: "+rel)
        data=(src/rel).read_bytes()
        request("files/phone/upload",data,{"drive":"0","path":parent,"name":name})
        if "--resume-elf-size" in sys.argv or len(data)>1000:
            item=listing(parent).get(name.casefold(),{})
            if item.get("size")!=len(data):raise RuntimeError("Upload size mismatch: "+rel)
            unverified.append(rel);print("Uploaded; size verified only:",rel,flush=True);continue
        try: got=request("files/phone/download",query={"drive":"0","path":rel},raw=True)
        except Exception:
            item=listing(parent).get(name.casefold(),{})
            if item.get("size")!=len(data):raise
            unverified.append(rel)
            print("Uploaded; size verified only:",rel,flush=True)
            continue
        if got!=data:raise RuntimeError("Read-back mismatch: "+rel)
        print("Verified",rel,flush=True)
    print("Install complete. Launch 0:/ZBin/BalletMini/BalletMini.elf from the phone.")
    if unverified:print("Read-back hashes NOT verified:",", ".join(unverified))
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("Install stopped:",e,flush=True)
        sys.exit(1)
