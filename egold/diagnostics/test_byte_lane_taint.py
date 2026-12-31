#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify byte-lane provenance on an independent synthetic C166 fixture."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board):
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
        image[0x80:0x82]=b"\x02\x00"
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy()
        env["EGOLD_BYTE_TAINT"]="1"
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
                    for _ in range(64):t("readw 0x800080")
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x12,0x200)
                    reg(0x1b,0xf800);reg(0x1c,0xfd00)
                    # MOVB RL2,NOR; MOVB RH2,immediate; CMPB/JMPR on both.
                    # Transfer RL2 through RAM and zero-extend into word R8,
                    # then overwrite R2 with immediate to invalidate both lanes.
                    insns=[
                        (0xf4f3,0x0080), # MOVB register byte 4, NOR
                        (0xf5e7,0x0012), # MOVB byte 5, #12
                        (0xf547,0x0012), # CMPB byte 5, #12
                        (0x002d,),       # JMPR Z, next instruction
                        (0xf447,0x0002), # CMPB byte 4, #2
                        (0x002d,),
                        (0xf4f7,0xf3d0), # MOVB RAM, byte 4
                        (0xf8c2,0xf3d0), # MOVBZ R8, RAM
                        (0xf846,0x0002), # CMP R8, #2
                        (0x002d,),
                        (0xf266,0xffff), # AND R2, #ffff (C/V constant)
                        (0x008d,),       # JMPR C, constant flag origin
                        (0x004d,),       # JMPR V, constant flag origin
                        (0x003d,),       # JMPR NZ, data-derived
                        (0x003d,),
                        (0xf2e6,0x0000), # MOV R2, #0
                        (0xf447,0x0000), # CMPB byte 4, #0
                        (0x002d,),
                    ]
                    pc=0xf300;ends=[]
                    for insn in insns:
                        for word in insn:
                            t(f"writew 0x{pc:x} 0x{word:x}");pc+=2
                        ends.append(pc)
                    reg(0x10,0xf300,4)
                    def snap():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        return struct.unpack("<I",raw[32:36])[0],struct.unpack("<16H",raw[:32])
                    reports=[]
                    for _ in insns:
                        rsp(gs,"s");reports.append(snap())
                    out["all_instructions_completed"]=all(a[0]==b for a,b in zip(reports,ends))
                    out["low_byte_data_and_high_byte_independent"]=reports[1][1][2]==0x1202
                    out["ram_roundtrip_zero_extend"]=reports[7][1][8]==2
                    out["logic_preserves_data_but_not_constant_flag_labels"]=reports[10][1][2]==0x1202
                    out["word_overwrite_clears_value"]=reports[15][1][2]==0
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-lane-cond ns=(-?\d+) classes=(\d+) count=(\d+)",line)
            if m:events.append((int(m[2]),int(m[3])))
        # No NOR in untouched high byte, NOR in two low/extended conditions,
        # no stale NOR after full word overwrite. Only fixed source masks.
        out["exact_byte_lane_provenance"]=events==[(64,1),(65,1),(65,2),(0,1),(0,2),(65,4),(64,2)]
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
        print("Synthetic lane categories:",events)
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Byte lane fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
