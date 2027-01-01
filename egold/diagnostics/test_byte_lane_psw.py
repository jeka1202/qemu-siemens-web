#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic TRAP/RETI flag provenance with a separate dummy NOR handler."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,metadata=False):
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
        # TRAP 0x30 uses vector offset 0xc0 with default scale 0.
        image[0xc0:0xc8]=struct.pack("<4H",0xf0e6,0x0001,0x002d,0x00fb)
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy()
        env["EGOLD_BYTE_TAINT"]="1"
        if metadata:
            env["EGOLD_SYNTHETIC_PSW_METADATA"]="1"
            env["EGOLD_LITERAL_OFFSET"]="256"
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
                    # PMB7850 boot ROM overlays segment zero at reset. The
                    # dummy handler cannot execute until its code view is exposed.
                    # Relocate the boot ROM to segment one using SYSCON.ROMS1,
                    # preserving all unrelated control bits in the synthetic machine.
                    syscon=int(t("readw 0xff12").split()[1],16)
                    t(f"writew 0xff12 0x{syscon|0x1000:x}")
                    actual=int(t("readw 0xff12").split()[1],16)
                    out["synthetic_vector_rom_relocated"]=bool(actual & 0x1000)
                    vector=[int(t(f"readw 0x{0x10000c0+i*2:x}").split()[1],16) for i in range(4)]
                    out["dummy_handler_visible_in_code_space"]=vector == [0xf0e6,0x0001,0x002d,0x00fb]
                    print("Synthetic vector preconditions:",json.dumps(out))
                    assert out["synthetic_vector_rom_relocated"] and out["dummy_handler_visible_in_code_space"], "Synthetic vector mapping not established"
                    for _ in range(64):t("readw 0x800080")
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x12,0x200)
                    reg(0x1b,0xf800);reg(0x1c,0xfd00)
                    # CMPB seeds Z label from NOR; handler changes flags, RETI restores.
                    reg(0x11,0)
                    insns=[(0xf4f3,0x0080),(0xf447,0x0002),(0x609b,),(0x002d,)]
                    pc=0xf300
                    for insn in insns:
                        for word in insn:
                            t(f"writew 0x{pc:x} 0x{word:x}");pc+=2
                    # Main and handler actual instruction boundaries.
                    ends=[0xf304,0xf308,0xc0,0xc4,0xc6,0xf30a,0xf30c]
                    reg(0x10,0xf300,4)
                    def snap():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        return struct.unpack("<I",raw[32:36])[0],struct.unpack("<16H",raw[:32])
                    reports=[]
                    for i,expected in enumerate(ends):
                        rsp(gs,"s");reports.append(snap())
                        if reports[-1][0]!=expected:
                            print("Synthetic TRAP/RETI divergence step:",i)
                            break
                    out["trap_handler_and_return_completed"]=len(reports)==len(ends) and all(a[0]==b for a,b in zip(reports,ends))
                    out["handler_executed_original_dummy_instruction"]=len(reports)>=4 and reports[3][1][0]==1
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[];meta={}
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-lane-cond ns=(-?\d+) classes=(\d+) count=(\d+)",line)
            if m:events.append((int(m[2]),int(m[3])))
            m=re.fullmatch(r"egold-synthetic-psw-meta (save|before-restore|restored) z_classes=(\d+) form=(\d+) left=(\d+) right=(\d+) left_kind=(\d+) right_kind=(\d+) origin=(\d+) left_origin=(\d+) right_origin=(\d+)",line)
            if m:meta.setdefault(m[1],[]).append(tuple(map(int,m.groups()[1:])))
        out["saved_psw_restores_original_label"]=events==[(0,1),(65,1)]
        if metadata:
            saved=meta.get("save",[]);during=meta.get("before-restore",[]);restored=meta.get("restored",[])
            out["metadata_events_complete"]=len(saved)==len(during)==len(restored)==1
            out["comparison_metadata_saved"]=bool(saved and saved[0][:6]==(65,2,65,0,2,1) and saved[0][6]&2 and saved[0][7]&2 and saved[0][8]==0)
            out["handler_changes_metadata"]=bool(saved and during and saved[0]!=during[0])
            out["restored_complete_provenance"]=bool(saved and restored and saved[0]==restored[0])
            print("Synthetic PSW metadata categories:",meta)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
        print("Synthetic trap flag categories:",events)
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Trap flag fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--metadata",action="store_true")
    a=p.parse_args();run(a.qemu,a.board,a.metadata)
