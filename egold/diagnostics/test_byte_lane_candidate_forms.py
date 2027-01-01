#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify flag form and operand masks on live synthetic candidate regions."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,untagged=False,constant_origins=False):
    if constant_origins and not untagged:raise ValueError('constant origin needs zero-tag fixture')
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
        marker=b"Wrong Software";image[0x100:0x100+len(marker)]=marker
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy()
        env["EGOLD_BYTE_TAINT"]="1"
        env["EGOLD_LANE_CONTROL"]="1"
        env["EGOLD_LANE_ALL_CATEGORIES"]="1" if untagged else "0"
        env["EGOLD_LANE_CONSTANT_ORIGINS"]="1" if constant_origins else "0"
        env["EGOLD_LANE_RUNTIME_TOUCH"]="0"
        env.pop("EGOLD_LANE_FFS_RANGES",None)
        env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_OFFSET"]=str(0x100)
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
                    # Same actual source gates a forward interval and a conditional call.
                    # Marker is then read outside both active regions.
                    if untagged:
                        # Known immediate sources for both R2/R4 byte aliases.
                        t("writew 0xf2fc 0xf2e6");t("writew 0xf2fe 0x0202")
                    for addr,word in [
                        (0xf300,0xf4e6 if untagged else 0xf4f3),(0xf302,0x0202 if untagged else 0x0080),
                        (0xf304,0xf446 if untagged else 0xf447),(0xf306,0x0000), # CMP(word)/CMPB; not equal
                        (0xf308,0x022d),                 # JMPR Z, skip CALLA
                        (0xf30a,0x30ca),(0xf30c,0xf340), # CALLA NZ
                        (0xf30e,0xf4f2),(0xf310,0x0100), # outside marker read
                        (0xf340,0xf4f2),(0xf342,0x0100), # in gate marker read
                        (0xf344,0x00cb)]:
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    ends=[0xf304,0xf308,0xf30a,0xf340,0xf344,0xf30e,0xf312]
                    if untagged:ends.insert(0,0xf300)
                    reg(0x10,0xf2fc if untagged else 0xf300,4)
                    def snap():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        return struct.unpack("<I",raw[32:36])[0],struct.unpack("<16H",raw[:32])
                    reports=[]
                    for _ in ends:
                        rsp(gs,"s");reports.append(snap())
                    out["actual_region_and_conditional_call_executed"]=all(a[0]==b for a,b in zip(reports,ends))
                    skip=int(untagged)
                    out["both_marker_reads_match"]=reports[4+skip][1][4]==int.from_bytes(marker[:2],"little") and reports[6+skip][1][4]==int.from_bytes(marker[:2],"little")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[];detail=[];capacity=[];candidates=[];candidate_capacity=[];origins=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-lane-control ns=(-?\d+) event=(\d+) forward=(\d+) forward_classes=(\d+) calls=(\d+) call_classes=(\d+) overflow=(\d+)",line)
            if m:events.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-control-detail ns=(-?\d+) event=(\d+) relation=(\d+) kind=(\d+) classes=(\d+) count=(\d+)",line)
            if m:detail.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-control-capacity ns=(-?\d+) event=(\d+) high_water=(\d+) dropped=(\d+)",line)
            if m:capacity.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-candidate ns=(-?\d+) event=(\d+) rank=(\d+) kind=(\d+) classes=(\d+) flags=(\d+) forms=(\d+) left=(\d+) right=(\d+)",line)
            if m:candidates.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-candidate-capacity ns=(-?\d+) event=(\d+) emitted=(\d+) capped=(\d+)",line)
            if m:candidate_capacity.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-candidate-origin ns=(-?\d+) event=(\d+) rank=(\d+) kind=(\d+) classes=(\d+) left_origin=(\d+) right_origin=(\d+)",line)
            if m:origins.append(tuple(map(int,m.groups()[1:])))
        tag=0 if untagged else 65
        out["gated_marker_inherits_source_and_later_marker_does_not"]=events==[(1,1,tag,1,tag,0),(2,0,0,0,0,0)]
        out["control_call_scope_not_conflated_with_ancestor_interval"]=detail==[(1,0,1,tag,1),(1,1,0,tag,1)]
        out["control_capacity_no_loss"]=capacity==[(1,2,0),(2,2,0)]
        print("Synthetic control region categories:",events)
        out["candidate_forms_and_operands_match_real_compare"]=sorted(candidates)==[(1,0,1,tag,2,2,tag,0),(1,1,0,tag,2,2,tag,0)]
        out["candidate_output_not_capped"]=candidate_capacity==[(1,2,0),(2,0,0)]
        if constant_origins:
            out["constant_through_gpr_and_immediate_rhs"]=sorted(origins)==[(1,0,1,0,128,128),(1,1,0,0,128,128)]
            print("Synthetic constant origin categories:",origins)
        print("Synthetic control scope detail:",detail,capacity)
        print("Synthetic candidate forms:",candidates,candidate_capacity)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Synthetic control region fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--untagged",action="store_true")
    p.add_argument("--constant-origins",action="store_true")
    a=p.parse_args();run(a.qemu,a.board,a.untagged,a.constant_origins)
