#!/usr/bin/env python3
"""Bounded native SoC trace with a logical flash dump mapped as test RAM (not NOR)."""
import argparse, hashlib, json, pathlib, struct, subprocess, tempfile, time, sys
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"qemu"))
from smoke import connect,QMP

MIB=1024*1024

def elf_from_logical(raw):
    if len(raw) not in (14*MIB,16*MIB):
        raise ValueError("Expected a 14 or 16 MiB logical address image")
    base=16*MIB-len(raw)
    # EM_C166=116, 32-bit little endian, one PT_LOAD containing file bytes.
    ident=b"\x7fELF"+bytes([1,1,1,0])+bytes(8)
    hdr=ident+struct.pack("<HHIIIIIHHHHHH",2,116,1,base,52,0,0,52,32,1,0,0,0)
    ph=struct.pack("<IIIIIIII",1,4096,base,base,len(raw),len(raw),5,1)
    return hdr+ph+bytes(4096-len(hdr)-len(ph))+raw,base

def run(binary,flash,model):
    raw=flash.read_bytes()
    image,base=elf_from_logical(raw)
    digest=hashlib.sha256(raw).hexdigest()
    result={"model":model,"image_bytes":len(raw),"image_sha256":digest,"logical_base":hex(base),
            "test_ram_mapping":True,"real_nor_model":False,"lcd_boot_verified":False,"samples":[]}
    with tempfile.TemporaryDirectory(prefix="egold-boot-") as tmp:
        root=pathlib.Path(tmp); elf=root/"logical.elf"; elf.write_bytes(image); qm=root/"qmp"
        cmd=[str(binary.resolve()),"-M","c166-test,peripheral-profile=pmb7850","-cpu","c166s",
             "-display","none","-serial","null","-monitor","none","-S","-qmp","unix:"+str(qm)+",server=on,wait=off",
             "-kernel",str(elf),"-d","unimp,guest_errors"]
        with (root/"err").open("w+b") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log)
            try:
                with connect(qm,proc) as sock:
                    q=QMP(sock)
                    for delay in (0,.005,.05,.2):
                        if delay:
                            q.call("cont");time.sleep(delay);q.call("stop")
                        result["samples"].append({"wall_interval":delay,"registers":q.hmp("info registers")[:2000],
                           "syscon":q.hmp("xp /1hx 0xff12").strip(),"status":q.call("query-status")})
                    q.call("quit");result["qmp_ok"]=True
            except Exception as exc:
                result["error"]=str(exc)[:500]
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                size=log.seek(0,2)
                log.seek(max(0,size-1800))
                result["unimplemented_log_tail"]=log.read().decode(errors="replace")
    result["original_unchanged"]=hashlib.sha256(flash.read_bytes()).hexdigest()==digest
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path)
    p.add_argument("flash",type=pathlib.Path)
    p.add_argument("--model",choices=["C60","M55"],required=True)
    p.add_argument("--report",type=pathlib.Path,required=True)
    a=p.parse_args()
    report=run(a.qemu,a.flash,a.model)
    text=json.dumps(report,indent=2)
    print(text);a.report.write_text(text+"\n")
    assert report.get("qmp_ok"),"native logical-image probe failed"
