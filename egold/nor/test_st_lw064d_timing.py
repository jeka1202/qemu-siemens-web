#!/usr/bin/env python3
"""Test both full 16-word timings with deterministic wear, synthetic array only."""
import argparse,pathlib,sys,subprocess,tempfile,os,json,re
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest

def run(binary,board,candidate):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0020, pid = 0x0017, time-min = 1000, time-max = 1000 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..20]" = "A[1..21]", A21 = "GND", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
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
        env=os.environ.copy();env["EGOLD_ST_LW064D_T192"]="1" if candidate else "0"
        env["EGOLD_ST_SHUTDOWN_OBSERVE"]="1";env["EGOLD_ST_LW064D_LOCK"]="0"
        # A word ending in the signature opcode must remain ordinary data.
        env["EGOLD_ST_X16_SIGNATURE"]="1"
        env["EGOLD_ST_ALL_PROGRAM_VERIFY"]="1"
        duration=192000 if candidate else 256000
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    def write(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def read(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def step(ns):t(f"clock_step {ns}")
                    base=0x400000;write(0xff0c,0xc480)
                    write(base,0x98);out["coarse_cfi_unchanged"]=read(base+2*0x20)==8
                    write(base,0xff)
                    a=base+0x200;write(a,0xe8);write(a,15)
                    pattern=[0x1290+i for i in range(16)]
                    for i,value in enumerate(pattern):write(a+2*i,value)
                    write(a,0xd0);out["initial_busy"]=not bool(read(a)&0x80)
                    step(duration-1);out["busy_at_minus_one"]=not bool(read(a)&0x80)
                    step(1);out["ready_at_deadline"]=bool(read(a)&0x80)
                    write(a,0xff)
                    out["dummy_words_verified"]=[read(a+i*2) for i in range(16)]==pattern
                    out["backing_unchanged"]=flash.read_bytes()==image
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        logged=logpath.read_text(errors="replace")
        a=re.search(r"egold-first-buffer-start words=(\d+) planned_ns=(\d+)",logged)
        b=re.search(r"egold-first-buffer-complete polls=(\d+) duration_ns=(\d+) last_busy_gap_ns=(-?\d+)",logged)
        out["exact_buffer_observation"]=bool(a and b and tuple(map(int,a.groups()))==(16,duration) and tuple(map(int,b.groups()))==(2,duration,1))
        before=[int(x) for x in re.findall(r"egold-before-first-buffer category=(20|1[0-9]|[0-9])",logged)]
        out["exact_before_buffer_observation"]=before==[10,19,3,7]+[9]*18
        out["exact_after_buffer_observation"]=[int(x) for x in re.findall(r"egold-after-first-buffer category=(20|1[0-9]|[0-9])",logged)]==[0,3]
        inv=re.search(r"egold-first-buffer-invariant targets=(\d+) committed=(\d+) exact=(\d+) impossible=(\d+) bad_and=(\d+)",logged)
        out["exact_program_invariant"]=bool(inv and tuple(map(int,inv.groups()))==(16,16,16,0,0))
        reads=re.findall(r"egold-first-buffer-array-read category=([01]) coverage=(\d+)",logged)
        out["all_synthetic_words_read_back"]=bool(reads and max(int(c) for _,c in reads)==16)
        all_words=re.findall(r"egold-ordinary-program ns=-?\d+ size=(\d+) exact=(\d+) impossible=(\d+) bad_and=(\d+)",logged)
        out["all_program_observer_exact_16"]=all_words==[("2","1","0","0")]*16
    print(json.dumps({"candidate":candidate,**out},indent=2))
    assert all(v is True for v in out.values()),"ST synthetic timing mismatch"

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args()
    for candidate in (False,True):run(a.qemu,a.board,candidate)
