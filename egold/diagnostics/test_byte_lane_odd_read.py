#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Physical C166S direct/indirect odd external load footprint; synthetic RAM.

The actual addressed high byte belongs to low lane for indirect read and
high lane for direct read. Unobserved code fetch provenance stays unknown.
"""
import argparse,json,os,pathlib,re,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp

def run(binary,board,direct):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        tmp=pathlib.Path(tmp);logpath=tmp/"category.log"
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        env=os.environ.copy();env.update(EGOLD_BYTE_TAINT="1",EGOLD_LANE_RAM_WRITERS="1",
            EGOLD_LANE_CONSTANT_ORIGINS="1",EGOLD_LANE_RUNTIME_TOUCH="0",EGOLD_LANE_ODD_READ_VERIFY="1")
        env.pop("EGOLD_LANE_FFS_RANGES",None)
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
             "-display","none","-monitor","none","-serial","none","-S","-nic","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
             "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off",
             "-d","guest_errors","-D",str(logpath)]
        with (tmp/"process.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts,connect_tcp(gp,proc) as gs:
                    q=QMP(qs);t=qtest(ts)
                    def reg(n,v,size=2):
                        assert rsp(gs,f"P{n:x}="+v.to_bytes(size,"little").hex())=="OK"
                    def readw(a):
                        return int(t(f"readw 0x{a:x}").split()[1],16)
                    # Same physical-board RAM mapping as test_isa_golden_move.
                    t("writew 0xfe18 0x000a");t("writew 0xff14 0x0480")
                    reg(0x21,0x1680);reg(0x12,0x77);reg(0x13,0x78);reg(0x14,0x78);reg(0x15,3)
                    reg(0x19,0xfc00);reg(0x1a,0xfb00);reg(0x1b,0xf800);reg(0x1c,0xfd00);reg(0x11,0)
                    t("writew 0x1dfff8 0x1234");t("writew 0x1dfffa 0x9abc")
                    out["external_ram_fixture_initialized"]=readw(0x1dfff8)==0x1234 and readw(0x1dfffa)==0x9abc
                    # Create known runtime shadow ancestry for addressed RAM.
                    # MOV R5,#1234; MOV 3ff8,R5; load R7 via odd external address.
                    # R6 points at 3ff9 for the indirect form.
                    reg(6,0x3ff9)
                    program=(0xf5e6,0x1234,0xf5f6,0x3ff8)+( (0xf7f2,0x3ff9) if direct else (0x76a8,) )+(0x00cc,)
                    for i,w in enumerate(program):t(f"writew 0x{0xf300+2*i:x} 0x{w:x}")
                    reg(0x10,0xf300,4);rsp(gs,"s");rsp(gs,"s")
                    out["seed_word_written"]=readw(0x1dfff8)==0x1234 and readw(0x1dfffa)==0x9abc
                    rsp(gs,"s")
                    raw=bytes.fromhex(rsp(gs,"g"));val=struct.unpack_from("<H",raw,14)[0]
                    out["actual_read_lane"]=(val>>8)==0x12 if direct else val==0x0012
                    out["illopa_flag_set"]=bool(readw(0xffac)&4)
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        results=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-synthetic-odd-read kind=(\d+) low=(\d+) high=(\d+) low_origin=(\d+) high_origin=(\d+)",line)
            if m:results.append(tuple(map(int,m.groups())))
        expected=[(3,32,64,0,161)] if direct else [(0,64,0,161,0)]
        out["read_shadow_lanes_exact"]=results==expected
        print("Synthetic odd-read shadow categories:",results)
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Odd-word read footprint fixture failed"
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("qemu",type=pathlib.Path);ap.add_argument("board",type=pathlib.Path)
    a=ap.parse_args();run(a.qemu,a.board,False);run(a.qemu,a.board,True)
