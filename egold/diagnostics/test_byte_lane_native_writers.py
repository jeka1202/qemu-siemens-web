#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify exact label preservation at a completed native PEC transfer."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,writer_origins=False):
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
        cfg.write_text(config+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0089, pid = 0x0017 }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..21]" = "A[1..22]", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        image=bytearray(b"\xff")*(8*1024*1024)
        marker=b"Wrong Software";offset=0x100
        image[offset:offset+len(marker)]=marker
        image[0x80:0x82]=b"\x02\x00"
        image[0x90:0x92]=b"\xe0\xf3"
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_PEC_BUS_OBSERVE"]="1";env["EGOLD_BYTE_TAINT"]="1";env["EGOLD_LANE_PEC_VERIFY"]="1"
        if writer_origins:
            env["EGOLD_LANE_RAM_WRITERS"]="1";env["EGOLD_LANE_CONSTANT_ORIGINS"]="1"
            env["EGOLD_LANE_RUNTIME_TOUCH"]="0";env.pop("EGOLD_LANE_FFS_RANGES",None)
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
                    # Physical C166S test uses GPT T4 (IC36), level14/group0,
                    # PECC channel0, fixed source and destination, count=2.
                    t("writew 0xff0c 0xc480")
                    for _ in range(64):t("readw 0x800080")
                    t("writew 0xff64 0")
                    for addr,word in [(0xf3d0,0x0000),(0xf3d2,0xffff),(0xf3e0,0x1234),
                                      (0xfce0,0xf3d0),(0xfce2,0xf3d2),
                                      (0xfed0,0),(0xfec0,2)]:
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    # Actual CPU creates the label: low byte from NOR, high immediate.
                    # Trigger the native GPT/PEC in the same way as the earlier fixture.
                    first=[(0xf4f3,0x0080),(0xf5e7,0x0011),
                           (0xf2f6,0xf3d0),(0xb2e6,0x00f8)]
                    pc=0xf300
                    for insn in first:
                        for word in insn:
                            t(f"writew 0x{pc:x} 0x{word:x}");pc+=2
                    for addr in range(pc,0xf342,2):t(f"writew 0x{addr:x} 0x00cc")
                    out["pec_pointer_and_control_setup"]=(int(t("readw 0xfce0").split()[1],16)==0xf3d0 and int(t("readw 0xfce2").split()[1],16)==0xf3d2 and int(t("readw 0xfec0").split()[1],16)==2)
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x12,0x200)
                    reg(0x1b,0xf800);reg(0x1c,0xfd00)
                    reg(0x11,0x0800)
                    reg(0x10,0xf300,4)
                    out["core_interrupt_enabled"]=(int.from_bytes(bytes.fromhex(rsp(gs,"g"))[36:38],"little")&0x0800)!=0
                    if rsp(gs,"Z0,f342,2")!="OK":raise RuntimeError("fixture breakpoint")
                    rsp(gs,"c")
                    out["reached_bounded_nop_end"]=struct.unpack("<I",bytes.fromhex(rsp(gs,"g"))[32:36])[0]==0xf342
                    out["single_native_pec_word"]=int(t("readw 0xf3d2").split()[1],16)==0x1102
                    out["count_decreased_once"]=int(t("readw 0xfec0").split()[1],16)&255==1
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-pec-bus ns=(-?\d+) group=([0-7]) count=(\d+)",line)
            if m:events.append((int(m[2]),int(m[3])))
        out["exact_internal_bus_categories"]=events==[(0,1),(4,1)]
        labels=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-lane-pec-check width=(\d+) source=(\d+) target=(\d+) same=(\d+)",line)
            if m:labels.append(tuple(map(int,m.groups())))
        out["native_pec_preserves_both_byte_labels"]=labels==[(2,65,65,1)]
        if writer_origins:
            writes=[]
            for line in logpath.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-synthetic-pec-writer source=(\d+) target=(\d+)",line)
                if m:writes.append(tuple(map(int,m.groups())))
            out["CPU_store_and_PEC_ancestry_distinguished"]=writes==[(1,3)]
            print("Synthetic CPU/PEC ancestry:",writes)
        print("Synthetic native PEC label copy:",labels)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Native byte lane provenance fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--writer-origins",action="store_true")
    a=p.parse_args();run(a.qemu,a.board,a.writer_origins)
