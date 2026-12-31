#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify consumption of an explicit synthetic RAM store near an IDCHIP branch."""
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
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset);env["EGOLD_LITERAL_POINTER"]="1";env["EGOLD_LITERAL_BRANCH"]="1";env["EGOLD_IDCHIP_PATH"]="1"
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
                    reg(0x1b,0xf800);reg(0x1c,0xfd00);reg(6,offset)
                    # CALLA f340 -> CALLA f380 -> 7 reads -> RET -> RET.
                    for addr,word in [(0xf300,0x00ca),(0xf302,0xf340),
                                      (0xf304,0xf4f2),(0xf306,offset),
                                      (0xf340,0xf4f2),(0xf342,0xf07c),(0xf344,0xf4f6),(0xf346,0xf3d0),
                                      (0xf348,0xf4f2),(0xf34a,0xf3d0),(0xf34c,0xf5e6),(0xf34e,1),
                                      (0xf350,0x4500),(0xf352,0x4148),(0xf354,0x013d),(0xf356,0x44f0),
                                      (0xf358,0xf4f6),(0xf35a,0xf3d2),(0xf35c,0xf4f2),(0xf35e,0xf3d2),(0xf360,0x00ca),(0xf362,0xf380),(0xf364,0x00cb)]:
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    for n in range(7):
                        t(f"writew 0x{0xf380+4*n:x} 0xf4f2")
                        t(f"writew 0x{0xf382+4*n:x} 0x{offset+2*n:x}")
                    t("writew 0xf39c 0x00cb")
                    reg(0x10,0xf300,4)
                    def snap():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        return struct.unpack("<I",raw[32:36])[0],struct.unpack("<H",raw[8:10])[0]
                    rsp(gs,"s");first=snap()[0]
                    for _ in range(6):rsp(gs,"s") # fixed SCU IDCHIP load, RAM store/load, immediate, ADD, CMP
                    rsp(gs,"s");branch=snap()[0]
                    rsp(gs,"s");after_store,synthetic_value=snap()
                    out["explicit_successor_store"]=after_store==0xf35c and int(t("readw 0xf3d2").split()[1],16)==synthetic_value
                    rsp(gs,"s");after_load,loaded_value=snap()
                    out["explicit_successor_readback"]=after_load==0xf360 and loaded_value==synthetic_value
                    rsp(gs,"s");second=snap()[0]
                    out["taken_branch_skips_instruction"]=branch==0xf358
                    out["nested_calls_execute"]=first==0xf340 and second==0xf380
                    got=[]
                    for _ in range(7):
                        rsp(gs,"s");got.append(snap()[1])
                    out["word_reads_match"]=b"".join(x.to_bytes(2,"little") for x in got)==marker
                    rsp(gs,"s");ret1=snap()[0]
                    rsp(gs,"s");ret2=snap()[0]
                    out["nested_returns_execute"]=ret1==0xf364 and ret2==0xf304
                    rsp(gs,"s") # outside both call frames, one final literal word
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
        out["ordinary_literal_coverage"]=bool(events) and max(x[3] for x in events)==len(marker)
        out["mapped_reads_matched"]=sum(1 for x in events if x[1] in (2,3))==8 and all(x[1] in (2,3) for x in events)
        contexts=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-context ns=(-?\d+) sites=(\d+) depth=(\d+) matched_returns=(\d+) resyncs=(\d+) pointer_frames=(\d+) nearest=(\d+) gap=(\d+)",line)
            if m:contexts.append(tuple(map(int,m.groups())))
        out["nested_context_matches"]=len(contexts)==8 and all(x[2]==2 and x[5]==2 and x[6]==1 for x in contexts[:7])
        out["return_context_matches"]=len(contexts)==8 and contexts[-1][2]==0 and contexts[-1][3]==2 and contexts[-1][1]==8
        branches=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-branch ns=(-?\d+) rank=(\d+) found=([01]) gap=(\d+) code=(\d+) taken=([01]) flag_gap=(\d+) flag_class=(\d+) flag_mem=(\d+) mask=(\d+)",line)
            if m:branches.append(tuple(map(int,m.groups())))
        out["exact_preceding_branch"]=len(branches)==2 and branches[0][1:]==(1,1,3,4,1,1,3,0,2) and branches[1][1]==2 and branches[1][2]==0
        inputs=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-branch-operands ns=(-?\d+) rank=(\d+) op=(\d+) left=(\d+) leftmem=(\d+) right=(\d+) rightmem=(\d+)",line)
            if m:inputs.append(tuple(map(int,m.groups())))
        out["arithmetic_ancestor_retains_ram_category"]=len(inputs)==1 and inputs[0][1:]==(1,8,8,2,1,0)
        ram=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-public-literal-branch-ram ns=(-?\d+) rank=(\d+) leftwriter=(\d+) leftsource=(\d+) rightwriter=(\d+) rightsource=(\d+)",line)
            if m:ram.append(tuple(map(int,m.groups())))
        out["ram_producer_retains_idchip_category"]=len(ram)==1 and ram[0][1:]==(1,1,5,0,0)
        path_events=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-idchip-path ns=(-?\d+) group=(\d+) count=(\d+)",line)
            if m:path_events.append((int(m[2]),int(m[3])))
        out["conditional_possible_idchip_ram_origin"]=path_events==[(2,1)]
        shape=[];follow=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-idchip-shape ns=(-?\d+) op=(\d+) left=(\d+) right=(\d+) la=(\d+) ra=(\d+) gap=(\d+)",line)
            if m:shape.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-idchip-follow-store ns=(-?\d+) group=(\d+) count=(\d+)",line)
            if m:follow.append((int(m[2]),int(m[3])))
        out["exact_synthetic_idchip_comparison_shape"]=shape==[(8,8,1,1,0,1)]
        out["observed_successor_ram_store"]=(0,1) in follow
        near=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-idchip-near-ram ns=(-?\d+) group=(\d+) count=(\d+)",line)
            if m:near.append((int(m[2]),int(m[3])))
        out["both_marked_ram_bytes_written_and_consumed"]=(0,2) in near and (1,2) in near
        out["explicit_register_store_class"]=(4,2) in near and (8,2) in near and not any(g in (5,9) for g,n in near)
        out["implicit_call_stack_lifetime"]=(12,2) in near and (13,2) in near


        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Literal observer fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
