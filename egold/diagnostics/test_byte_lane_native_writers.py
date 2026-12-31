#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify native PEC labels, byte-specific bit conditions, and operand-only provenance."""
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
        marker=b"Wrong Software";offset=0x100
        image[offset:offset+len(marker)]=marker
        image[0x80:0x82]=b"\x02\x00"
        image[0x90:0x92]=b"\xe0\xf3"
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_PEC_BUS_OBSERVE"]="1";env["EGOLD_BYTE_TAINT"]="1"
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
                    # Test actual PEC destination in R6, and bit-specific origin.
                    # Then access R2 low lane through its physical IRAM alias.
                    # Finally use a NOR-derived pointer, but data from RAM.
                    after=[
                        (0xf6f2,0xf3d2),(0xf646,0x1102),(0x002d,),
                        (0xf68a,0x1000),(0xf68a,0x8000),
                        (0xf8c2,0xfc04),(0xf846,0x0002),(0x002d,),
                        (0xf4f2,0x0090),(0x84a8,),(0xf846,0x1234),(0x002d,),
                    ]
                    pc=0xf342;ends=[]
                    for insn in after:
                        for word in insn:
                            t(f"writew 0x{pc:x} 0x{word:x}");pc+=2
                        ends.append(pc)
                    end=pc
                    t(f"writew 0x{end:x} 0x00cc")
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
                    if rsp(gs,"z0,f342,2")!="OK":raise RuntimeError("remove fixture breakpoint")
                    print("Synthetic PEC prefix:", {k:v for k,v in out.items()}, flush=True)
                    # PEC has already completed. Keep the CPU comparisons isolated
                    # from subsequent GPT requests and debugger resume state.
                    # This is only the synthetic fixture, not a guest boot override.
                    saved=bytes.fromhex(rsp(gs,"g"))
                    reg(0x11,int.from_bytes(saved[36:38],"little")&~0x0800)
                    reg(0x10,0xf342,4)
                    out["post_pec_setup_still_at_start"]=struct.unpack("<I",bytes.fromhex(rsp(gs,"g"))[32:36])[0]==0xf342
                    completed=0
                    for index,expected in enumerate(ends):
                        try:
                            rsp(gs,"s")
                            data=bytes.fromhex(rsp(gs,"g"))
                        except (OSError,RuntimeError):
                            print("Synthetic post-PEC step timeout:",index,flush=True)
                            break
                        if struct.unpack("<I",data[32:36])[0]!=expected:
                            observed=struct.unpack("<I",data[32:36])[0]
                            print("Synthetic post-PEC step divergence:",index,
                                  "unchanged" if observed==(0xf342 if index==0 else ends[index-1]) else
                                  "low-vector" if observed<0x1000 else "other",flush=True)
                            break
                        completed+=1
                    print("Synthetic post-PEC steps completed:",completed,flush=True)
                    data=bytes.fromhex(rsp(gs,"g"))
                    out["all_post_pec_instructions_completed"]=struct.unpack("<I",data[32:36])[0]==end
                    regs=struct.unpack("<16H",data[:32])
                    out["actual_word_in_r6"]=regs[6]==0x1102
                    out["actual_indirect_read"]=regs[8]==0x1234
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
        flags=[];bits=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-lane-cond ns=(-?\d+) classes=(\d+) count=(\d+)",line)
            if m:flags.append((int(m[2]),int(m[3])))
            m=re.fullmatch(r"egold-lane-bit-cond ns=(-?\d+) classes=(\d+) count=(\d+)",line)
            if m:bits.append((int(m[2]),int(m[3])))
        out["native_pec_and_gpr_alias_preserve_origin"]=flags[:2]==[(65,1),(65,2)]
        out["nor_pointer_does_not_taint_ram_value"]=flags==[(65,1),(65,2),(2,1)]
        out["bit_condition_distinguishes_byte_lanes"]=bits==[(65,1),(64,1)]
        print("Synthetic native lane flags:",flags,"bits:",bits)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Native byte lane provenance fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
