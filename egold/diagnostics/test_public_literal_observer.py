#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic ordinary flash marker validates fixed-literal CPU read filter.
No original firmware, protection access or raw trace publication.
"""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,profile=None):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        cfg=root/"board.toml";config=board.read_text(encoding="utf-8")
        for before,after in (
            ("size = 0x200000","size = 0x80000"),
            ('"A[0..19]" = "A[1..20]"','"A[0..17]" = "A[1..18]"'),
            ('CS1 = "CS_SRAM"','CS2 = "CS_SRAM"')):
            if config.count(before)!=1:raise ValueError("fixture board layout changed")
            config=config.replace(before,after)
        flash_config="""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
"""
        if profile in ("st-control","st-x16"):
            flash_config=flash_config.replace("0x0089","0x0020")
        cfg.write_text(config+flash_config,encoding="utf-8")
        image=bytearray(b"\xff")*(8*1024*1024)
        marker=b"Wrong Software";offset=0x100
        image[offset:offset+len(marker)]=marker
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset)
        if profile:
            env.update(EGOLD_ST_SHUTDOWN_OBSERVE="1",EGOLD_NOR_SIGNATURE_TRACE="1",
                       EGOLD_ST_X16_SIGNATURE="1" if profile=="st-x16" else "0")
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-monitor","none","-serial","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=0,align=off,sleep=off",
             "-d","guest_errors","-D",str(logpath)]
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def reg(n,v,size=2):
                        if rsp(gs,f"P{n:x}="+v.to_bytes(size,"little").hex())!="OK":raise RuntimeError("register setup")
                    t("writew 0xff0c 0xc480")
                    # Ordinary reads ensure mapped flash is in normal array mode.
                    for _ in range(64):t("readw 0x800100")
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x12,0x200)
                    got=[]
                    for n in range(0,len(marker),2):
                        t("writew 0xf300 0xf4f2") # MOV R4, mem
                        t(f"writew 0xf302 0x{offset+n:x}")
                        reg(0x10,0xf300,4);rsp(gs,"s")
                        raw=bytes.fromhex(rsp(gs,"g"))
                        got.append(struct.unpack("<H",raw[8:10])[0])
                    out["word_reads_match"]=b"".join(x.to_bytes(2,"little") for x in got)==marker
                    if profile:
                        # This is an erased, synthetic device. A signature
                        # request serves the documented pair, or leaves both
                        # locations in array mode on the uncorrected ST chip.
                        def cpu_pair():
                            pair=[]
                            for delta in (0,2):
                                t("writew 0xf300 0xf4f2")
                                t(f"writew 0xf302 {delta}")
                                reg(0x10,0xf300,4)
                                rsp(gs,"s")
                                pair.append(int.from_bytes(bytes.fromhex(rsp(gs,"g"))[8:10],"little"))
                            return pair
                        expected=[0x89 if profile=="intel" else 0x20,0x17]
                        t("writew 0x800000 0x90")
                        out["narrow_signature"]=cpu_pair()==expected
                        for _ in range(80):t("readw 0x800000")
                        t("writew 0x800000 0xff")
                        for _ in range(512):t("readw 0x800100")
                        t("writew 0x800000 0xa590")
                        out["wide_signature"]=cpu_pair()==([0xffff]*2 if profile=="st-control" else expected)
                        t("writew 0x800000 0xff")
                        out["array_restored"]=cpu_pair()==[0xffff]*2
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal ns=(-?\d+) group=([0123]) count=(\d+) coverage=(\d+)",line)
            if m:events.append(tuple(map(int,m.groups())))
        if profile:
            from nor_signature_trace import SignatureTrace
            sig=SignatureTrace()
            for line in logpath.read_text(errors="replace").splitlines():sig.observe(line)
            windows=sig.summary()["windows"]
            command=["cpu_command_device","cpu_command_vendor","device_responder","vendor_responder"]
            array=["cpu_array_device_slot","cpu_array_vendor_slot","cpu_romd"]
            out["signature_routing"]=(len(windows)==2 and not windows[0]["wide"] and
                windows[0]["declared"] and windows[0]["sources"]==command and windows[1]["wide"] and
                windows[1]["declared"]==(profile!="st-control") and
                windows[1]["sources"]==(array if profile=="st-control" else command))
            categories=re.findall(r"egold-before-first-buffer category=(\d+)",logpath.read_text(errors="replace"))
            out["query_budget_survives_repetition"]=categories[:3]==["6","19","3"] and len(categories)<10
        out["ordinary_literal_coverage"]=bool(events) and max(x[3] for x in events)==len(marker)
        out["mapped_reads_matched"]=sum(1 for x in events if x[1] in (2,3))==7 and all(x[1] in (2,3) for x in events)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Literal observer fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--signatures",action="store_true")
    a=p.parse_args()
    for profile in (("intel","st-control","st-x16") if a.signatures else (None,)):
        if profile:print("Synthetic command routing",profile)
        run(a.qemu,a.board,profile)
