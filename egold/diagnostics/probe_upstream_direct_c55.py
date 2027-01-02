#!/usr/bin/env python3
"""Isolated upstream PMB7850 direct-DSP C55 probe.
Only original public hash and LCD summary; no raw frame, firmware or HMP
state published. This is a different upstream build, not DSP-only A/B.
"""
from pathlib import Path
import argparse,hashlib,json,os,re,subprocess,tempfile,time
from c60_identity_boot import QMP,connect_tcp,port,keypad_path
from other_egold_cold import inspect_ppm_frame

FW24="e4d2ce52008ba703ad9c03163f0806e3f3d72d5fd44f4ad08abd51884750948f"
ERROR_RGB="17913accf85a3a6adedc78f6087e23e3f71d6b637bab60b9270bef3387b37052"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def probe(binary,board,image):
    assert image.stat().st_size==0x800000 and sha(image)==FW24
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);log=root/"private.log";err=root/"private-stderr.log"
        frame=root/"private.ppm"
        qp=port()
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve())+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(image.resolve()),
             "-display","none","-serial","none","-monitor","none","-S","-nic","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-accel","tcg,thread=single,vcpu-timers=on","-d","guest_errors","-D",str(log)]
        env=os.environ.copy()
        env["EGOLD_ST_X16_SIGNATURE"]="1"
        env["EGOLD_SSC_HALF_DUPLEX_TX"]="1"
        result={"upstream_candidate":True,"board_realized":False,"clock_progress":False,
                "released_power":False,"natural_exit":False,"known_wrong_software":False,
                "nonuniform_lcd_frames":0,"lcd_dimensions":[],"public_ocr_tokens":[]}
        phase="launch";seen=set();samples=[]
        with err.open("wb") as sink:
            p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=subprocess.DEVNULL,stderr=sink,env=env)
        try:
            with connect_tcp(qp,p) as qs:
                q=QMP(qs);phase="keypad";key=keypad_path(q)
                result["board_realized"]=True
                def clock():
                    m=re.search(r"EGOLD_UPSTREAM_CLOCK ns=(-?\d+)",q.hmp("info registers"))
                    if not m:raise RuntimeError("virtual clock marker unavailable")
                    return int(m.group(1))
                def capture():
                    try:
                        q.call("screendump",{"filename":str(frame),"format":"ppm"})
                        hdr=frame.read_bytes().split(b"\n",3)
                        if len(hdr)!=4 or hdr[0]!=b"P6":return
                        w,h=map(int,hdr[1].split());pixels=hdr[3]
                        if (w,h)!=(101,64) or len(pixels)!=w*h*3:return
                        result["lcd_dimensions"]=[w,h]
                        digest=hashlib.sha256(pixels).hexdigest()
                        if digest==ERROR_RGB:result["known_wrong_software"]=True
                        if digest not in seen and len(seen)<8:
                            seen.add(digest)
                            if len(set(pixels[i:i+3] for i in range(0,len(pixels),3)))>1:
                                result["nonuniform_lcd_frames"]+=1
                                samples.append((w,h,pixels))
                    except Exception:pass
                    finally:frame.unlink(missing_ok=True)
                phase="clock";start=clock()
                q.call("qom-set",{"path":key,"property":"power-key","value":True})
                q.call("cont");wall=time.monotonic();targets=iter((400,550,650,800,1000,1500,2000,2600,3200));target=next(targets,None)
                phase="boot"
                while p.poll() is None and time.monotonic()-wall<120:
                    try:elapsed=(clock()-start)//1000000
                    except Exception:
                        if p.poll() is not None:break
                        raise
                    result["clock_progress"]|=elapsed>0
                    if not result["released_power"] and elapsed>=700:
                        q.call("qom-set",{"path":key,"property":"power-key","value":False})
                        result["released_power"]=True
                    if target is not None and elapsed>=target:
                        capture()
                        while target is not None and elapsed>=target:target=next(targets,None)
                    if elapsed>=3500:break
                    time.sleep(.02)
                if p.poll() is None:
                    capture();q.call("quit")
                else:result["natural_exit"]=True
        except Exception as e:
            if p.poll() is not None and phase=="boot":
                result["natural_exit"]=True
            else:
                result["host_failure_phase"]=phase
                result["host_failure_type"]=type(e).__name__
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
        if log.is_file():
            counts=[int(n) for n in re.findall(r"egold-pcf8812-aggregate bytes=(\d+)",log.read_text(errors="replace"))]
            result["lcd_accepted_bytes_lower_bound"]=max(counts,default=0)
        # Inspect one real distinct foreground frame only. OCR is allowlisted;
        # no image, RGB hash or arbitrary recognized text leaves the runner.
        if samples and not result["known_wrong_software"]:
            w,h,pixels=samples[-1]
            obs=inspect_ppm_frame(w,h,pixels,root)
            result["public_ocr_tokens"]=obs.get("allowlisted_ocr_tokens",[])
        result["unchanged_image"]=sha(image)==FW24
        print("Upstream-C55-Result="+json.dumps(result,sort_keys=True))
        assert result["unchanged_image"],"Original image changed"
        # Host failures do not establish firmware behavior. Expose only
        # host configuration error categories before execution.
        if not result["board_realized"]:
            host=err.read_text(errors="replace")
            for marker in ("Property", "No such", "not found", "not supported", "Invalid", "Unknown", "not wired"):
                if marker.lower() in host.lower():print("Upstream-C55-Host-Category="+marker)
            raise SystemExit(2)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","image"):p.add_argument(n,type=Path)
    a=p.parse_args();probe(a.qemu,a.board,a.image)
