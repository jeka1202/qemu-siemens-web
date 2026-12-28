#!/usr/bin/env python3
"""Independent CPU check: public egold-dev C60 physical golden register ALU cases.
No telephone images, identifiers, firmware routines, or external device involved.
Only single register-register operations are selected; this is not full ISA validation.
"""
import argparse,json,pathlib,re,socket,struct,subprocess,sys,tempfile
root=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(root/"windows"))
sys.path.insert(0,str(root/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from c60_identity_boot import rsp

OP={name:i for i,name in enumerate(("add","addc","sub","subc","cmp","xor","and","or"))}
PATT=re.compile(r"^(addc?|subc?|cmp|xor|and|or)(b?)\s+(r[hl]?\d+),\s*(r[hl]?\d+)$",re.I)

def nums(s):
    return [int(v.strip(),0) for v in s.split(",")]

def words(block):
    return [v for line in re.findall(r"^\s*\.word\s+([^\r\n]+)",block,re.M) for v in nums(line)]

def updates(state,pairs):
    for i in range(0,len(pairs),2):
        state[pairs[i]]=pairs[i+1]

def reg_index(name,byte):
    if byte:
        assert name[1] in "lh"
        return int(name[2:])*2+(name[1]=="h")
    assert name[1].isdigit()
    return int(name[1:])

def encode(name):
    m=re.fullmatch(r"(addc?|subc?|cmp|xor|and|or)(b?)\s+([^,]+),\s*(.+)",name)
    if not m:return None
    op,byte,dst,src=m.groups();byte=bool(byte)
    prefix=(OP[op]<<4)|byte
    isreg=lambda x: bool(re.fullmatch(r"r[hl]?\d+",x))
    # All selected forms are ordinary documented ALU operations.
    if isreg(dst):
        n=reg_index(dst,byte)
        if isreg(src):return (prefix|(n<<12)|(reg_index(src,byte)<<8),)
        ind=re.fullmatch(r"\[r([0-3])(\+)?\]",src)
        if ind:return (prefix|8|(n<<12)|((12 if ind[2] else 8)<<8)|(int(ind[1])<<8),)
        if src.startswith("#"):
            imm=int(src[1:],0)
            if not src.startswith("#0x") and 0<=imm<8:return (prefix|8|(n<<12)|(imm<<8),)
            return (prefix|6|((0xf0+n)<<8),imm)
        if src.startswith("0x"):return (prefix|2|((0xf0+n)<<8),int(src,0))
    if dst.startswith("0x") and isreg(src):
        return (prefix|4|((0xf0+reg_index(src,byte))<<8),int(dst,0))
    return None

def load_cases(corpus,golden):
    corpus=corpus.read_text(encoding="utf-8")
    golden=golden.read_text(encoding="utf-8")
    h1=re.search(r"ISA_CORPUS_HASH 0x([0-9a-f]+)",corpus,re.I)[1]
    h2=re.search(r"ISA_GOLDEN_HASH 0x([0-9a-f]+)",golden,re.I)[1]
    assert h1.lower()==h2.lower(),"Physical golden revision mismatch"
    base=words(corpus.split("_isa_base:",1)[1].split("_isa_inputs:",1)[0])
    assert len(base)==92
    w=words(corpus.split("_isa_inputs:",1)[1].split(".globl _isa_codes",1)[0])
    gold=[nums(x) for x in re.findall(r"^\s*\.word\s+([^\r\n]+)",golden,re.M)]
    codes={}
    for m in re.finditer(r"^\.Lcode_(\d+):\s*\n([^\n]+)\n\s*jmps seg\(_isa_exit\), sof\(_isa_exit\)\s*\n\.Lcode_end_\1:",corpus,re.M):
        codes[int(m[1])]=m[2].strip().lower()
    pos=0;case=0;selected=[]
    while pos<len(w):
        ci,count=w[pos:pos+2];pos+=2
        st=base.copy();updates(st,w[pos:pos+count*2]);pos+=count*2
        g=gold[case];assert len(g)==1+g[0]*2
        exp=st.copy();updates(exp,g[1:])
        name=codes.get(ci,"")
        inst=encode(name)
        if inst is not None:
            assert all(i<17 or 60<=i<76 for i in g[1::2]),"Unexpected state change"
            selected.append((case,name,inst,st,exp))
        case+=1
    assert case==len(gold) and len(selected)>1176,(case,len(gold),len(selected))
    return h1,selected

def run(binary,board,corpus,golden):
    h,cases=load_cases(corpus,golden)
    rep={"corpus_hash":h,"source":"siemens-mobile-hacks/egold-dev physical C60, pinned revision",
         "subset":"single ALU register, immediate, direct and indirect word/byte; GPR, PSW, external memory compared",
         "selected":len(cases),"executed":0,"failed":0,"by_instruction":{},"examples":[]}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d, (pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                for sock in (qs,ts,gs):sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                q=QMP(qs);t=qtest(ts)
                def reg(n,v,size=2):
                    assert rsp(gs,f"P{n:x}="+v.to_bytes(size,"little").hex())=="OK"
                def snapshot():
                    raw=bytes.fromhex(rsp(gs,"g")[:76])
                    regs=list(struct.unpack("<16H",raw[:32]))
                    pc=struct.unpack("<I",raw[32:36])[0]
                    psw=struct.unpack("<H",raw[36:38])[0]
                    return regs+[psw&0x1f],pc
                addresses={inst:0xf300+4*i for i,inst in enumerate(sorted({c[2] for c in cases}))}
                assert max(addresses.values())+4<0xfa00
                for inst,code in addresses.items():
                    for i,word in enumerate(inst):t(f"writew 0x{code+2*i:x} 0x{word:x}")
                # Existing physical C60 PSRAM mapping test configuration.
                t("writew 0xfe18 0x000a");t("writew 0xff14 0x0480")
                reg(0x21,0x1680)
                reg(0x12,0x77);reg(0x13,0x78);reg(0x14,0x78);reg(0x15,3)
                reg(0x19,0xfc00);reg(0x1a,0xfb00)
                def ext_read():
                    return list(struct.unpack("<16H",bytes.fromhex(t("read 0x1dfff0 0x20").split()[1][2:])))
                for idx,name,inst,inputs,expected in cases:
                    t("write 0xfc00 0x20 0x"+struct.pack("<16H",*inputs[:16]).hex())
                    t("write 0x1dfff0 0x20 0x"+struct.pack("<16H",*inputs[60:76]).hex())
                    code=addresses[inst]
                    reg(0x11,inputs[16]);reg(0x10,code,4)
                    if rep["executed"]==0:
                        before,pc=snapshot()
                        assert before==inputs[:17] and pc==code,("initialization mismatch",before,inputs[:17],pc)
                        assert ext_read()==inputs[60:76],"External memory fixture mismatch"
                    stop=rsp(gs,"s")
                    got,pc=snapshot()
                    ext_actual=ext_read()
                    expected_gpr=expected[:16]+[expected[16]&0x1f]
                    ok=got==expected_gpr and ext_actual==expected[60:76] and pc==code+2*len(inst)
                    key=name.split()[0]
                    row=rep["by_instruction"].setdefault(key,{"passed":0,"failed":0})
                    row["passed" if ok else "failed"]+=1
                    rep["executed"]+=1
                    if not ok:
                        rep["failed"]+=1
                        if len(rep["examples"])<16:
                            rep["examples"].append({"case":idx,"instruction":name,"input_r4":inputs[4],
                              "input_r5":inputs[5],"input_flags":inputs[16],"diffs":[[i,e,v] for i,(e,v) in enumerate(zip(expected_gpr,got)) if e!=v],
                              "memory_diffs":[[i,e,v] for i,(e,v) in enumerate(zip(expected[60:76],ext_actual)) if e!=v],
                              "pc":pc,"stop":stop[:16]})
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    rep["cleanup_exit"]=p.wait(timeout=5)
                    if rep["cleanup_exit"]!=0:raise
        except Exception as e:rep["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);rep["log_tail"]=log.read()[-700:].decode(errors="replace")
    return rep

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("corpus",type=pathlib.Path);p.add_argument("golden",type=pathlib.Path)
    p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    r=run(a.qemu,a.board,a.corpus,a.golden)
    text=json.dumps(r,indent=2);a.report.write_text(text+"\n",encoding="utf-8");print(text)
    assert r["executed"]==r["selected"] and not r.get("harness_error") and not r["failed"],"Physical golden subset failed"
