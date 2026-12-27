import json, subprocess, shutil, sys, time, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
def health():
    try:
        with urllib.request.urlopen("http://127.0.0.1:9123/__health__",timeout=1) as r:
            data=json.load(r)
        return data if data.get("service")=="ballet-mini-local" else None
    except Exception: return None
def start():
    if health():return True
    node=shutil.which("node")
    if not node:return False
    import os
    env=dict(os.environ,BALLET_PYTHON=sys.executable)
    with (ROOT/"webui"/"runtime"/"ballet-server.log").open("ab") as log:
        p=subprocess.Popen([node,str(ROOT/"work"/"ballet-mini-server"/"src"/"main-local.js")],cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    for _ in range(25):
        if health():return True
        if p.poll() is not None:return False
        time.sleep(.2)
    return False
if __name__=="__main__":
    print("BalletMiniServer: http://10.0.2.2:9123" if start() else "BalletMiniServer failed")
    sys.exit(0 if health() else 1)
