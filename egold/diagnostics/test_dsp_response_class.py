#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate direct condition of an actual public DREAD response, not a fabricated value.
Synthetic input only; no handset firmware or raw response payload exported.
"""
import argparse,hashlib,json,os,pathlib,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"));sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest
from c60_identity_boot import rsp
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom,native_shared=False,transactions=False):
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
        env=os.environ.copy();env["EGOLD_LITERAL_TRACE"]="1";env["EGOLD_LITERAL_CONTEXT"]="1";env["EGOLD_LITERAL_OFFSET"]=str(offset);env["EGOLD_LITERAL_POINTER"]="1";env["EGOLD_LITERAL_BRANCH"]="1";env["EGOLD_LITERAL_INVOCATION_DIFF"]="0";env["EGOLD_DSP_STARTUP_PATH"]="0";env["EGOLD_DSP_RESPONSE_PATH"]="1";env["EGOLD_OAK_PACED"]="0"
        env["EGOLD_NATIVE_SHARED_RAM"]="1" if native_shared else "0"
        env["EGOLD_DSP_TX_BOUNDARY"]="1" if transactions else "0"
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-display","none","-monitor","none","-serial","none","-S",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=0,align=off,sleep=off",
             "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
             "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
             "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve()),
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
                    def ww(a,v):t(f"writew {a:#x} {v:#x}")
                    def rw(a):return int(t(f"readw {a:#x}").split()[1],16)
                    ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                    ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                    if native_shared:
                        ww(0xe808,0x4b31)
                        ww(0xe806,0x1234)
                        t("writeb 0xe806 0x5a")
                        out["shared_word3_low_byte_replicates"]=rw(0xe806)==0x5a5a
                        t("writeb 0xe807 0x3c")
                        out["shared_word3_high_byte_replicates"]=rw(0xe806)==0x3c3c
                        out["shared_neighbor_preserved"]=rw(0xe808)==0x4b31
                    ww(0xefe0,1);ww(0xefe0,0)
                    out["authentic_rom_startup"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                    def submit(command,addr,value=None):
                        ww(0xe800,command);ww(0xe802,addr);ww(0xe804,1)
                        if value is not None:ww(0xe806,value)
                        ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                        if rw(0xef3e)&1:raise RuntimeError("original ROM command incomplete")
                        return rw(0xe806)
                    submit(1,0x20,0x5a5a)
                    out["authentic_rom_dread"]=submit(4,0x20)==0x5a5a
                    reg(0x15,3)
                    words=(0x00cc,0x00cc,
                           0xf4f2,0xe806,0x012d,0x00cc,0xf446,0x5a5a,0x013d,0x00cc,
                           0xf6e6,0,0xf6f6,0xe806,
                           0xf4f2,0xe806,0xf446,0,0x013d,0x00cc)
                    if transactions:
                        # A second executed conditional uses the same MOV flags.
                        words=words[:6]+(0x012d,0x00cc)+words[6:]
                    for i,word in enumerate(words):
                        ww(0xf300+2*i,word)
                    end=0xf300+2*len(words);ww(end,0x00cc)
                    reg(0x10,0xf300,4)
                    if rsp(gs,f"Z0,{end:x},2")!="OK":raise RuntimeError("breakpoint")
                    rsp(gs,"c")
                    raw=bytes.fromhex(rsp(gs,"g"))
                    out["ordinary_cpu_program_completes"]=struct.unpack("<I",raw[32:36])[0]==end
                    out["mcu_overwrite_unchanged"]=rw(0xe806)==0
                    q.call("quit")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
        import re
        cats={}
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-dsp-response-path ns=-?\d+ category=([0-9]|1[0-3]) count=(\d+)",line)
            if m:
                cat,n=map(int,m.groups());cats[cat]=max(cats.get(cat,0),n)
        print("Synthetic response classes:",json.dumps(cats))
        out["rom_response_marked_read_once"]=cats.get(0,0)>=1 and cats.get(2)==2 and cats.get(4)==1 and cats.get(6,0)>=1
        out["rom_response_reaches_compare"]=cats.get(10,0)>=1 and cats.get(12,0)>=1
        direct=[]
        for line in logpath.read_text(errors="replace").splitlines():
            m=re.fullmatch(r"egold-dsp-response-direct ns=-?\d+ command=(\d+) slot=(\d+) form=(\d+) condition=(\d+) count=(\d+)",line)
            if m:direct.append(tuple(map(int,m.groups())))
        print("Synthetic direct response categories:",json.dumps(direct))
        out["direct_dread_data_condition_class"]=any(r[0]==5 and r[1]==2 and r[4]>=1 for r in direct)
        if transactions:
            boundary=[]
            for line in logpath.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-dsp-tx-boundary ns=-?\d+ phase=(\d+) executions=(\d+) sites=(\d+) transactions=(\d+) capped=(\d+)",line)
                if m:boundary.append(tuple(map(int,m.groups())))
            print("Synthetic boundary aggregate:",json.dumps(boundary))
            out["two_consumers_one_completed_exchange"]=any(r[0]==2 and r[1]>=2 and r[2]>=2 and r[3]==1 and r[4]==0 for r in boundary)
            fields=[]
            for line in logpath.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-dsp-tx-fields ns=-?\d+ host=(\d+) rom=(\d+) executions=(\d+)",line)
                if m:fields.append(tuple(map(int,m.groups())))
            print("Synthetic field group aggregate:",json.dumps(fields))
            out["public_dread_field_groups"]=any((host&3)==3 and (host&4)==0 and (rom&1)==1 and n>=2 for host,rom,n in fields)
        out["backing_unchanged"]=hashlib.sha256(flash.read_bytes()).digest()==hashlib.sha256(image).digest()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"DSP direct response classification fixture failed"
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("program",type=pathlib.Path);p.add_argument("data",type=pathlib.Path)
    p.add_argument("--native-shared",action="store_true")
    p.add_argument("--transactions",action="store_true")
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data,a.native_shared,a.transactions)
