from pathlib import Path
import argparse,hashlib,urllib.request,re,shutil,zipfile,subprocess,os,json
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def fetch(url,target,expected=None):
    with urllib.request.urlopen(url,timeout=90) as source,target.open("wb") as sink:
        shutil.copyfileobj(source,sink,1024*1024)
    if expected and sha(target)!=expected:raise RuntimeError("SHA mismatch: "+target.name)
def unpack(archive, dest):
    dest.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for e in z.infolist():
            if not (dest/e.filename).resolve().is_relative_to(dest.resolve()):raise RuntimeError("Unsafe archive")
        z.extractall(dest)
def main():
    a=argparse.ArgumentParser();a.add_argument("qemu_zip",type=Path);a.add_argument("output",type=Path);args=a.parse_args()
    src=Path(__file__).resolve().parent
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
    stage=root/"Siemens-Universal-Web-0.3"
    shutil.copytree(src,stage,ignore=shutil.ignore_patterns("build_release.py","__pycache__","runtime"))
    runtime=stage/"runtime";runtime.mkdir()
    cache=root/"downloads";cache.mkdir(exist_ok=True)
    embed=cache/"python.zip"
    fetch("https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip",embed,"9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38")
    unpack(embed,runtime/"python")
    (runtime/"python/python313._pth").write_text("python313.zip\n.\n../../webui\n",encoding="ascii")
    node=runtime/"node";node.mkdir()
    manifest=cache/"node-sha.txt";fetch("https://nodejs.org/dist/v26.15.1/SHASUMS256.txt",manifest)
    hash_node=re.search(r"(?m)^([0-9a-f]{64})\s+win-x64/node.exe$",manifest.read_text()).group(1)
    fetch("https://nodejs.org/dist/v26.15.1/win-x64/node.exe",node/"node.exe",hash_node)
    fetch("https://raw.githubusercontent.com/nodejs/node/v26.15.1/LICENSE",node/"LICENSE")
    unpack(args.qemu_zip,stage/"work/pmb887x-emu-bin-http-proxy")
    env=dict(os.environ,SIEMENS_QEMU_TRANSPARENT="1",PATH=str(node)+os.pathsep+str(runtime/"python")+os.pathsep+os.environ["PATH"])
    subprocess.run([str(runtime/"python/python.exe"),"-B","-c","import server,ssl,serial; assert server.QEMU_EXE.exists(); print('Embedded imports OK')"],cwd=stage,env=env,check=True)
    subprocess.run([str(node/"node.exe"),"--check",str(stage/"work/ballet-mini-server/src/main-local.js")],check=True)
    subprocess.run([str(stage/"work/pmb887x-emu-bin-http-proxy/qemu/qemu-system-arm.exe"),"--version"],check=True)
    # Exclude any transient state created by importing the server.
    archive=root/"Siemens-Universal-Web-0.3-win-x64.zip"
    omit={"runtime","phones","uploads","originals","backups","patched","repository","file_staging","__pycache__"}
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for p in sorted(stage.rglob("*")):
            rel=p.relative_to(stage)
            if not p.is_file() or (rel.parts[0]=="webui" and any(x in omit for x in rel.parts[1:])):continue
            z.write(p,str(Path(stage.name)/rel).replace("\\","/"))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
    (root/(archive.name+".sha256")).write_text(sha(archive)+"  "+archive.name+"\n")
    print(archive,archive.stat().st_size,sha(archive))
if __name__=="__main__":main()
