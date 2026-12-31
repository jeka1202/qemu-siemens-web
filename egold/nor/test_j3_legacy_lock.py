#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Ordinary block-lock behavior on independently erased synthetic J3A only."""
import argparse,pathlib,sys,subprocess,tempfile,os,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest

def run(binary,board,st=False):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..20]" = "A[1..21]", A21 = "GND", "DQ[0..15]" = "D[0..15]" }
""".replace("vid = 0x0089","vid = 0x0020" if st else "vid = 0x0089"),encoding="utf-8")
        flash=root/"synthetic.bin";image=b"\xff"*(8*1024*1024);flash.write_bytes(image)
        qp,tp=port(),port()
        while qp==tp:tp=port()
        logpath=root/"category.log"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-accel","qtest","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
             "-d","guest_errors","-D",str(logpath)]
        with (root/"qemu.log").open("w+b") as log:
            env=os.environ.copy();env["EGOLD_ST_LW064D_LOCK"]="1" if st else "0"
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    def write(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def read(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def step(ns):return int(t(f"clock_step {ns}").split()[1])
                    base=0x400000;write(0xff0c,0xc480)
                    a,b=base+0x20000,base+0x40000
                    def locked(addr):
                        write(base,0x90);yes=bool(read(addr+4)&1);write(base,0xff);return yes
                    def setlock(addr):
                        write(addr,0x60 if st else 0xab60);write(addr,0x01 if st else 0xcd01)
                        before=not bool(read(addr)&0x80)
                        if st:
                            write(addr,0xff)
                            before=before and not bool(read(addr)&0x80)
                            write(addr,0x70)
                        step(17999 if st else 63999);early=not bool(read(addr)&0x80)
                        step(1);ready=bool(read(addr)&0x80)
                        write(addr,0xff)
                        return before and early and ready
                    out["set_lock_wsm_timing"]=setlock(a) and setlock(b)
                    out["distinct_blocks_locked"]=locked(a) and locked(b) and not locked(base)
                    write(a+0x100,0x40);write(a+0x100,0x1234)
                    out["ordinary_locked_write_rejected"]=(read(a+0x100)&0x92)==0x92
                    write(base,0x50);write(base,0xff)
                    out["ordinary_locked_array_unchanged"]=read(a+0x100)==0xffff
                    # Global legacy clear is invoked only by the synthetic guest.
                    start_ns=step(1)
                    write(a,0x60);write(a,0xd0)
                    before=not bool(read(a)&0x80)
                    if st:
                        write(a,0xff)
                        before=before and not bool(read(a)&0x80)
                        write(a,0x70)
                    early_ns=step(749999999 if st else 499999999);early=not bool(read(a)&0x80)
                    exact_ns=step(1);ready=bool(read(a)&0x80)
                    if st:
                        late_ns=step(1000);late=bool(read(a)&0x80)
                        later_ns=step(1000000);later=bool(read(a)&0x80)
                        print(json.dumps({"synthetic_elapsed_early":early_ns-start_ns,"synthetic_elapsed_exact":exact_ns-start_ns,"synthetic_elapsed_late":late_ns-start_ns,"synthetic_elapsed_later":later_ns-start_ns,"synthetic_late_ready":late,"synthetic_later_ready":later}))
                    write(base,0xff)
                    if st:print(json.dumps({"synthetic_clear_busy_before":before,"synthetic_clear_busy_at_deadline_minus_one":early,"synthetic_clear_ready_at_deadline":ready}))
                    out["clear_lock_wsm_timing"]=before and early and ready
                    out["global_clear_two_blocks"]=not locked(a) and not locked(b)
                    out["unchanged_synthetic_backing"]=flash.read_bytes()==image
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        observed=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-j3-lock ns=(-?\d+) category=(\d+)",line)
            if m and not st:observed.append(tuple(map(int,m.groups())))
            if st:
                m=re.fullmatch(r"egold-st-lock category=([0-7])",line)
                if m:observed.append((0,int(m[1])))
        if st:print(json.dumps({"synthetic_st_lock_categories":[x[1] for x in observed]}))
        out["exact_lock_lifecycle"]=[x[1] for x in observed]==([0,1,7,3,0,1,7,3,6,2,7,4] if st else [1,3,1,3,2,4])
    print(json.dumps(out,indent=2));assert out and all(v is True for v in out.values()),"J3A ordinary block lock test failed"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--st",action="store_true")
    a=p.parse_args();run(a.qemu,a.board,a.st)
