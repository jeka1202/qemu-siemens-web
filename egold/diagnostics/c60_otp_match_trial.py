#!/usr/bin/env python3
"""Isolated, hash-pinned C60 FW27 diagnostic. Report only non-identity status."""
import argparse, json, pathlib, re, subprocess, sys, tempfile, time
from c60_identity_boot import (sha, EXPECTED, SERVICE, OFFSET, QMP, qtest,
                               port, connect_tcp, rsp, read_mem, keypad_path)

def stage(binary, board, flash, otp=None):
    result={"validation_reached":False,"frames":[]}
    recovered=None
    with tempfile.TemporaryDirectory() as d:
        root=pathlib.Path(d)
        cfg=root/"board.toml"
        props="vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200, c166-byte-writes = true"
        if otp is not None:
            assert len(otp)==256
            props+=', otp1-data = "'+otp.hex()+'"'
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {"""+props+"""}
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..22]" = "A[1..23]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(flash.resolve()),
             "-display","none","-serial","none","-monitor","none","-S","-nic","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-gdb",f"tcp:127.0.0.1:{gp}",
             "-qtest-log","NUL"]
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                q=QMP(qs);t=qtest(ts);gs.settimeout(15)
                path=keypad_path(q)
                q.call("qom-set",{"path":path,"property":"power-key","value":True})
                def pc():return int.from_bytes(bytes.fromhex(rsp(gs,"g"))[32:36],"little")
                def reg(name):
                    m=re.search(r"\b"+name+r"\s*=([0-9a-f]+)",q.hmp("info registers"),re.I)
                    return int(m.group(1),16)
                def stop_at(addr):
                    assert rsp(gs,f"Z0,{addr:x},2")=="OK"
                    stop=rsp(gs,"c")
                    assert stop.startswith("T") and pc()==addr
                    assert rsp(gs,f"z0,{addr:x},2")=="OK"
                if otp is None:
                    stop_at(0xce84c6)
                    result["validation_reached"]=True
                    result["decode_status"]=reg("R4")
                    assert result["decode_status"]==0
                    # Stack buffer used by original comparison; DPP1 is explicit at CE84BE.
                    page=int(t("readw 0xfe02").split()[1],16)
                    addr=page*0x4000+(reg("R0")&0x3fff)
                    data=read_mem(t,addr,8)
                    digits=[n for b in data[:7] for n in (b&15,b>>4)]
                    total=sum(n if i%2==0 else (2*n)//10+(2*n)%10 for i,n in enumerate(digits))
                    result["valid_original_format"]=(all(n<=9 for n in digits) and (data[7]&15)==0
                                                    and data[7]>>4==(-total)%10)
                    if result["valid_original_format"]:
                        # Virtual flash only, unmodified firmware, no physical device or network.
                        tmp=bytearray([255]*256);tmp[0x10:0x17]=data[:7]
                        recovered=bytes(tmp)
                else:
                    stop_at(0xce84c6)
                    result["decode_status"]=reg("R4")
                    page=int(t("readw 0xfe02").split()[1],16)
                    dest=page*0x4000+(reg("R0")&0x3fff)
                    source=reg("R9")*0x4000+(reg("R8")&0x3fff)
                    a=read_mem(t,dest,8)
                    b=read_mem(t,source,8)
                    result["eeprom_matches_supplied"]=a[:7]==otp[0x10:0x17]
                    result["guest_flash_buffer_matches_supplied"]=b[:7]==otp[0x10:0x17]
                    result["guest_flash_buffer_erased"]=b[:7]==b"\xff"*7
                    result["guest_checksum_matches"]=a[7]==b[7]
                    # Compare emulated bus readback privately, only in the paused isolated guest.
                    def wb(addr,val):t(f"writeb 0x{addr:x} 0x{val:x}")
                    def rw(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                    result["otp_property_loaded"]=q.call("qom-get",{"path":"/machine/peripheral/FLASH0","property":"otp1-data"})==otp.hex()
                    for base in (0x800000,0x400000,0):
                        wb(base+0xaaa,0xaa);wb(base+0x555,0x55);wb(base+0xaaa,0x88)
                        raw=b"".join(rw(base+0x10+j).to_bytes(2,"little") for j in (0,2,4,6))
                        wb(base+0xaaa,0xaa);wb(base+0x555,0x55);wb(base+0xaaa,0x90);wb(base,0)
                        result[f"secsi_bus_{base:x}_matches"]=raw[:7]==otp[0x10:0x17]
                        result[f"secsi_bus_{base:x}_erased"]=raw[:7]==b"\xff"*7
                    stop_at(0xce84ea)
                    result["validation_reached"]=True
                    result["comparison_status"]=reg("R4")
                    stop_at(0xac4840)
                    result["caller_status"]=reg("R4")
                    q.call("qom-set",{"path":path,"property":"power-key","value":False})
                    rsp(gs,"D")
                    q.call("cont")
                    for delay in (.05,.1,.1,.1,.2,.3,.5,1,2,4,8):
                        time.sleep(delay);q.call("stop")
                        frame=root/"frame.ppm"
                        try:
                            q.call("screendump",{"filename":str(frame),"format":"ppm"})
                            hdr=frame.read_bytes().split(b"\n",3)
                            w,h=map(int,hdr[1].split())
                            colors=len(set(hdr[3][i:i+3] for i in range(0,len(hdr[3]),3)))
                            result["frames"].append({"size":[w,h],"colors":colors,"pc":hex(reg("PC")),"cc7":t("readw 0xfe8e")})
                        except Exception:result["frames"].append({"capture_failed":True})
                        finally:frame.unlink(missing_ok=True)
                        if q.call("query-status").get("status")=="shutdown":break
                        q.call("cont")
                q.call("quit")
        except Exception as e:
            result["error_type"]=type(e).__name__
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
    return result,recovered

def main():
    p=argparse.ArgumentParser()
    for name in ("qemu","board","fullflash"):p.add_argument(name,type=pathlib.Path)
    p.add_argument("--service",type=pathlib.Path,required=True)
    p.add_argument("--report",type=pathlib.Path,required=True)
    a=p.parse_args()
    original=a.fullflash.read_bytes();vendor=a.service.read_bytes()
    assert len(original)==0xe00000 and sha(original)==EXPECTED
    assert len(vendor)==0x1000000 and sha(vendor)==SERVICE
    candidate=bytearray(b"\xff"*OFFSET+original)
    assert sum(x!=255 and x==y for x,y in zip(vendor[OFFSET:],candidate[OFFSET:]))==sum(x!=255 for x in vendor[OFFSET:])==7290208
    candidate[0x70000:0x80000]=vendor[0x70000:0x80000]
    assert candidate[0x7fffc:0x80000]==b"\xff"*4
    candidate[0x7fffc:0x80000]=bytes.fromhex("fa07f0ff")
    report={"model":"C60 FW27","offline_only":True,"diagnostic_reconstructed_vector":True}
    with tempfile.TemporaryDirectory() as d:
        flash=pathlib.Path(d)/"candidate.bin";flash.write_bytes(candidate)
        result,otp=stage(a.qemu,a.board,flash)
        report["original"]=result
        if otp is not None:
            report["matched"],_=stage(a.qemu,a.board,flash,otp)
        del otp
    s=json.dumps(report,indent=2)
    a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert report["original"]["validation_reached"],"Diagnostic did not reach validation"
if __name__=="__main__":main()
