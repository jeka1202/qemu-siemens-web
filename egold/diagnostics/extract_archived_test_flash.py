#!/usr/bin/env python3
"""Extract exactly one public 16 MiB BIN for offline unchanged boot trial.
Never execute archive executables, inspect identity regions or publish data.
No path extraction: stream selected member directly to disposable file.
"""
import argparse,hashlib,pathlib,re,subprocess
def extract(archive,destination):
    r=subprocess.run(["7z","l","-slt",str(archive)],capture_output=True,text=True,check=True,encoding="utf-8",errors="replace")
    selected=[]
    for section in re.split(r"\r?\n\r?\n",r.stdout):
        fields={}
        for line in section.splitlines():
            if " = " in line:
                k,v=line.split(" = ",1);fields[k]=v
        if fields.get("Size")=="16777216" and fields.get("Path","").lower().endswith(".bin"):
            selected.append(fields["Path"])
    if len(selected)!=1:raise RuntimeError("Expected exactly one 16 MiB BIN")
    # Member names stay local; all output is private disposable test data.
    with destination.open("wb") as f:
        r=subprocess.run(["7z","x","-so","-y",str(archive),selected[0]],stdout=f,stderr=subprocess.DEVNULL)
    if r.returncode or destination.stat().st_size!=16777216:
        destination.unlink(missing_ok=True);raise RuntimeError("Unable to extract exact 16 MiB test member")
    print("Exact firmware member size: 16777216; SHA256:",hashlib.sha256(destination.read_bytes()).hexdigest())
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("archive",type=pathlib.Path);p.add_argument("destination",type=pathlib.Path);a=p.parse_args();extract(a.archive,a.destination)
