#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify ordinary NOR origin metadata survives RAM and ALU transport."""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile,time
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,runtime_touch=False,ffs_geometry=None):
    if runtime_touch and ffs_geometry:
        raise ValueError('Mutually exclusive provenance modes')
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
        image[0x80:0x82]=b"\x03\x00" if runtime_touch else b"\x02\x00"
        marker=b"Wrong Software";image[0x100:0x100+len(marker)]=marker
        flash=root/"synthetic.bin";flash.write_bytes(image)
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        logpath=root/"private-categories.log"
        env=os.environ.copy()
        env["EGOLD_BYTE_TAINT"]="1"
        env["EGOLD_LANE_RUNTIME_TOUCH"]="1" if runtime_touch else "0"
        env.pop("EGOLD_LANE_FFS_RANGES",None)
        if ffs_geometry:
            env["EGOLD_LANE_FFS_RANGES"]="0:32768" if ffs_geometry=="inside" else "32768:65536"
        env["EGOLD_LANE_CONTROL"]="1"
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
                    if runtime_touch:
                        # Program an independent ordinary dummy NOR word. While
                        # the timer runs, execute only a local self-loop in RAM.
                        t("writew 0xf300 0xff0d") # JMPR UC,-1
                        reg(0x10,0xf300,4)
                        t("writew 0x800080 0x40")
                        t("writew 0x800080 0x0002")
                        status=0
                        for _ in range(10):
                            q.call("cont")
                            time.sleep(.05)
                            q.call("stop")
                            status=int(t("readw 0x800080").split()[1],16)
                            if status&0x80:
                                break
                        out["ordinary_program_ready_without_error"]=bool(status&0x80) and not bool(status&0x30)
                        t("writew 0x800080 0xff")
                        out["ordinary_program_changes_dummy_word"]=int(t("readw 0x800080").split()[1],16)==2
                    # Same actual source gates a forward interval and a conditional call.
                    # Marker is then read outside both active regions.
                    for addr,word in [
                        (0xf300,0xf4f3),(0xf302,0x0080),
                        (0xf304,0xf4f7),(0xf306,0xf3d0),
                        (0xf308,0xf4f3),(0xf30a,0xf3d0),
                        (0xf30c,0xf467),(0xf30e,0x00ff),
                        (0xf310,0xf447),(0xf312,0x0000),
                        (0xf314,0x022d),
                        (0xf316,0x30ca),(0xf318,0xf340),
                        (0xf31a,0xf4f2),(0xf31c,0x0100),
                        (0xf340,0xf4f2),(0xf342,0x0100),
                        (0xf344,0x00cb)]:
                        t(f"writew 0x{addr:x} 0x{word:x}")
                    ends=[0xf304,0xf308,0xf30c,0xf310,0xf314,0xf316,0xf340,0xf344,0xf31a,0xf31e]
                    reg(0x10,0xf300,4)
                    def snap():
                        raw=bytes.fromhex(rsp(gs,"g"))
                        return struct.unpack("<I",raw[32:36])[0],struct.unpack("<16H",raw[:32])
                    reports=[]
                    for _ in ends:
                        rsp(gs,"s");reports.append(snap())
                    out["actual_region_and_conditional_call_executed"]=all(a[0]==b for a,b in zip(reports,ends))
                    out["both_marker_reads_match"]=reports[7][1][4]==int.from_bytes(marker[:2],"little") and reports[9][1][4]==int.from_bytes(marker[:2],"little")
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        events=[];detail=[];capacity=[];candidates=[];candidate_capacity=[];shapes=[];origins=[]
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
            m=re.fullmatch(r"egold-lane-candidate-shape ns=(-?\d+) event=(\d+) rank=(\d+) kind=(\d+) classes=(\d+) flags=(\d+) forms=(\d+) left_kind=(\d+) right_kind=(\d+) age=(\d+) span=(\d+)",line)
            if m:shapes.append(tuple(map(int,m.groups()[1:])))
            m=re.fullmatch(r"egold-lane-candidate-origin ns=(-?\d+) event=(\d+) rank=(\d+) kind=(\d+) classes=(\d+) left_origin=(\d+) right_origin=(\d+)",line)
            if m:origins.append(tuple(map(int,m.groups()[1:])))
        out["gated_marker_inherits_source_and_later_marker_does_not"]=events==[(1,1,65,1,65,0),(2,0,0,0,0,0)]
        out["control_call_scope_not_conflated_with_ancestor_interval"]=detail==[(1,0,1,65,1),(1,1,0,65,1)]
        out["control_capacity_no_loss"]=capacity==[(1,2,0),(2,2,0)]
        print("Synthetic control region categories:",events)
        out["candidate_forms_and_operands_match_real_compare"]=sorted(candidates)==[(1,0,1,65,2,2,65,0),(1,1,0,65,2,2,65,0)]
        out["candidate_output_not_capped"]=candidate_capacity==[(1,2,0),(2,0,0)]
        print("Synthetic control scope detail:",detail,capacity)
        out["candidate_shape_real_gpr_and_immediate"]=sorted(shapes)==[(1,0,1,65,2,2,2,1,0,0),(1,1,0,65,2,2,2,1,0,1)]
        print("Synthetic candidate forms:",candidates,candidate_capacity)
        origin=0 if env.get('EGOLD_LANE_EXACT_ORIGINS')=='1' else 98|(128 if runtime_touch or ffs_geometry=='inside' else 0)
        out["ordinary_origin_survives_ram_and_alu"]=sorted(origins)==[(1,0,1,65,origin,0),(1,1,0,65,origin,0)]
        print("Synthetic candidate shapes:",shapes)
        print("Synthetic ordinary NOR origins:",origins)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Synthetic control region fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("--runtime-touch",action="store_true")
    p.add_argument('--ffs-geometry',choices=('inside','outside'))
    a=p.parse_args();run(a.qemu,a.board,a.runtime_touch,a.ffs_geometry)
