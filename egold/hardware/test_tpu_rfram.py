#!/usr/bin/env python3
"""Synthetic RF RAM window checks; no firmware or RF/DSP responses."""
import argparse,json,os,pathlib,subprocess,sys,tempfile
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
             "-global","pmb7850-tpu.egold-rfram="+("on" if enabled else "off"),
             "-global","pmb7850-tpu.egold-tgerb-no-counter-reset="+("on" if enabled else "off"),
             "-global","pmb7850-tpu.egold-code11-gp2="+("on" if enabled else "off"),
             "-global","pmb7850-tpu.egold-compare1-fdis-independent="+("on" if enabled else "off")]
        with (d/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    # XBUS window 1, E000, 2 KiB; public TPU ID confirms map.
                    t("writew 0xf016 0x0e03");t("writew 0xf116 0x048f")
                    def read(addr):return int(t(f"readw 0x{addr:x}").split()[1],16)
                    result={"window_mapped":read(0xe008)==0xaf01,
                            "initial_empty":read(0xe080)==0 and read(0xe3fe)==0}
                    t("writew 0xe080 0x12a5");t("writew 0xe3fe 0x5a21")
                    t("writew 0xe400 0x33cc")
                    result["independent_rf_bounds"]=(read(0xe080),read(0xe3fe))==((0x12a5,0x5a21) if enabled else (0,0))
                    result["independent_event_ram"]=read(0xe400)==0x33cc
                    # The measured model starts TINI at E060. E048 is TGERB.
                    t("writew 0xe060 1");t("clock_step 60000")
                    before=read(0xe034);t("writew 0xe048 1");after=read(0xe034)
                    result["tgerb_live_counter_profile"]=before>0 and after==(before if enabled else 0)
                    # Synthetic GP2 routing: physical public EXI6 B and rising edge.
                    # Code11 -> GP2 remains a decoder hypothesis, tested only for plumbing.
                    for selected in (True,False):
                        t("writew 0xe060 0");t("writew 0xff94 0")
                        t("writew 0xf1c0 0x1000");t(f"writew 0xf1da {0x1000 if selected else 0:#x}")
                        t("writew 0xe400 0");t("writew 0xe402 100");t("writew 0xe404 0x2c0")
                        t("writew 0xe040 0");t("writew 0xe042 3");t("writew 0xe060 1")
                        t("clock_step 60000")
                        result["gp2_selected" if selected else "gp2_disabled"]=bool(read(0xff94)&0x80)==(enabled and selected)
                    # Comparator 1 only: E060.TINI=1, FDIS=0, IC65 guest mask.
                    for guest_enabled in (True,False):
                        t("writew 0xe060 0");t("writew 0xe042 0")
                        t("writew 0xe026 100");t(f"writew 0xf18e {0x40 if guest_enabled else 0:#x}")
                        t("writew 0xe060 1");t("clock_step 60000")
                        result["compare1_guest_enabled" if guest_enabled else "compare1_guest_disabled"]=bool(read(0xf18e)&0x80)==(enabled and guest_enabled)
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        return result
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args()
    out={"off":run(a.qemu,a.board,False),"on":run(a.qemu,a.board,True)}
    print(json.dumps(out));assert all(all(x.values()) for x in out.values()),"RF RAM fixture failed"
