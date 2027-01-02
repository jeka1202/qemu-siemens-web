#!/usr/bin/env python3
"""Measured PMB7850 module-clock divider across TPU, GPT, CAPCOM."""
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
             "-global","pmb7850-tpu.egold-tgerb-no-counter-reset=off",
             "-global","pmb7850-tpu.egold-code11-gp2=off"]
        category_log=d/"frame-clock-categories.log"
        env=os.environ.copy();env["EGOLD_TPU_FRAME_OBSERVE"]="1";env["EGOLD_TPU_NORMAL_FRAME"]="0";env["EGOLD_CGU_MEASURED_MODULE_CLK"]=str(int(enabled));env["EGOLD_CGU_MODULE_CLK_OBSERVE"]="1"
        with (d/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd+["-d","guest_errors","-D",str(category_log)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    # XBUS window 1, E000, 2 KiB; public TPU ID confirms map.
                    t("writew 0xf016 0x0e03");t("writew 0xf116 0x048f")
                    def read(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                    result={"window_mapped":read(0xe008)==0xaf01}
                    t("writew 0xf014 0x0ef0");t("writew 0xf114 0x14bf")
                    t("writew 0xefd0 0x8000");t("writew 0xe060 0")
                    t("writew 0xe022 9999");t("writew 0xe042 0")
                    t("writew 0xe060 1");t("clock_step 100000")
                    first=read(0xe034)
                    t("writew 0xefd0 0");t("clock_step 100000")
                    second=read(0xe034)
                    t("writew 0xefd0 0x8003");t("clock_step 100000")
                    third=read(0xe034)
                    result["oscillator_rate"]=first==433
                    result["independent_module_div2_and_fraction"]=second==(650 if enabled else 866)
                    result["return_to_div1_with_pll"]=third==(1083 if enabled else 1300)
                    # Fresh measured oscillator and selected normal frame.
                    for connected in (False,True):
                        t("writew 0xe060 0")
                        t(f"writew 0xefd0 {3 if connected else 0x8000}")
                        t("writew 0xe060 1")
                        ns=4615385 if enabled and connected else 2307693
                        t(f"clock_step {ns-1}")
                        before=read(0xe034)
                        t("clock_step 1")
                        after=read(0xe034)
                        result["full_frame_"+("connected" if connected else "oscillator")]=before==9999 and after==0
                    # Same timer configuration; only MODULE_CLK changes with PLL off.
                    t("writew 0xe060 0")
                    t("writew 0xefd0 0x8000")
                    t("writew 0xff48 0");t("writew 0xfe48 0")
                    t("writew 0xff50 0");t("writew 0xfe50 0")
                    t("writew 0xff48 0x40");t("writew 0xff50 0x40")
                    g0,c0=read(0xfe48),read(0xfe50)
                    t("clock_step 100000")
                    g1,c1=read(0xfe48),read(0xfe50)
                    t("writew 0xefd0 0");t("clock_step 100000")
                    g2,c2=read(0xfe48),read(0xfe50)
                    def ratio(first,second):
                        return first>4 and second>0 and abs(first-second*(2 if enabled else 1))<=3
                    result["gpt_module_ratio"]=ratio((g1-g0)&0xffff,(g2-g1)&0xffff)
                    result["capcom_module_ratio"]=ratio((c1-c0)&0xffff,(c2-c1)&0xffff)
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        seen=set()
        for line in category_log.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-tpu-frame-clock ns=-?\d+ pll=([01]) period_class=([012]) rate=(13|26) count=\d+",line)
            if m:seen.add(tuple(map(int,m.groups())))
        print("Synthetic full frame clock classes:",json.dumps(sorted(seen)))
        result["frame_clock_classes"]={(0,0,26),(1,0,13 if enabled else 26)}.issubset(seen)
        return result
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args()
    out={"off":run(a.qemu,a.board,False),"on":run(a.qemu,a.board,True)}
    print(json.dumps(out));assert all(all(x.values()) for x in out.values()),"Measured CGU module clock fixture failed"
