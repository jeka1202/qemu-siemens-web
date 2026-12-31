#!/usr/bin/env python3
"""Synthetic group-mask update within an active TPU frame."""
import argparse,json,os,pathlib,re,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"))
sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest

def run(binary,board,enabled):
    with tempfile.TemporaryDirectory() as tmp:
        d=pathlib.Path(tmp);cfg=d/"board.toml"
        cfg.write_text(board.read_text(encoding="utf-8")+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0020, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        flash=d/"synthetic.bin";flash.write_bytes(b"\xff"*(8*1024*1024))
        qp,tp=port(),port()
        while qp==tp:tp=port()
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-accel","qtest","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
             "-global","pmb7850-tpu.egold-measured=on",
             "-global","pmb7850-tpu.egold-tgerb-no-counter-reset=on",
             "-global","pmb7850-tpu.egold-code11-gp2=off"]
        category_log=d/"group-categories.log"
        env=os.environ.copy();env["EGOLD_TPU_GROUP_OBSERVE"]="1";env["EGOLD_TPU_GROUP_FILTER"]="1";env["EGOLD_TPU_GROUP_FRAME_LATCH"]=str(int(enabled))
        with (d/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd+["-d","guest_errors","-D",str(category_log)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    # XBUS window 1, E000, 2 KiB; public TPU ID confirms map.
                    t("writew 0xf016 0x0e03");t("writew 0xf116 0x048f")
                    def read(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                    result={"window_mapped":read(0xe008)==0xaf01}
                    t("writew 0xe060 0")
                    # C60 public group-zero reference plus a synthetic
                    # disabled lower group 1 and enabled upper group 17.
                    t("writew 0xe048 1");t("writew 0xe046 2")
                    t("writew 0xe022 9999")
                    for idx,(group,tick) in enumerate(((0,100),(1,200),(17,300))):
                        base=0xe400+6*idx
                        t(f"writew {base:#x} {(group<<9):#x}")
                        t(f"writew {base+2:#x} {tick:#x}")
                        t(f"writew {base+4:#x} 0x80")
                    t("writew 0xe040 0");t("writew 0xe042 9")
                    t("writew 0xe060 3");t("clock_step 10000")
                    # Change group enable while first entry is prefetched.
                    # With live masks the next group1 entry is now enabled.
                    # With frame latching it remains disabled for this frame.
                    t("writew 0xe048 3");t("clock_step 100000")
                    result["counter_advanced"]=read(0xe034)>300
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        categories={};forwarded=0
        for line in category_log.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-tpu-group ns=-?\d+ category=(\d+) count=(\d+) filtered=([01])",line)
            if m:
                cat,count,flag=map(int,m.groups())
                if flag!=1:raise RuntimeError("fixture profile mismatch")
                categories[cat]=max(categories.get(cat,0),count)
            m=re.fullmatch(r"egold-tpu: ns=-?\d+ group=3 write=1 count=(\d+)",line)
            if m:forwarded=max(forwarded,int(m[1]))
        print("Synthetic TPU group classes:",json.dumps(categories),"forwarded=",forwarded)
        result["group_classes"]=categories==({0:2,1:1,2:1,4:3,8:1,10:1} if enabled else {0:3,4:3,8:1,10:1})
        result["exact_forward_count"]=forwarded==(2 if enabled else 3)
        return result
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args()
    out={"off":run(a.qemu,a.board,False),"on":run(a.qemu,a.board,True)}
    print(json.dumps(out));assert all(all(x.values()) for x in out.values()),"TPU frame-latched group fixture failed"
