#!/usr/bin/env python3
"""Independent CPU check: public egold-dev C60 physical golden move and address cases.
No telephone images, identifiers, firmware routines, or external device involved.
Only single MOV-family operations are selected; this is not full ISA validation.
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
    m=re.fullmatch(r"(movbz|movbs|movb|mov)\s+([^,]+),\s*(.+)",name)
    if not m:return None
    op,dst,src=m.groups();byte=op=="movb"
    isreg=lambda x: bool(re.fullmatch(r"r[hl]?\d+",x))
    ismem=lambda x: bool(re.fullmatch(r"0x[0-9a-f]+",x))
    ptr=lambda x: re.fullmatch(r"\[(-)?r(\d+)(\+)?\]",x)
    disp=lambda x: re.fullmatch(r"\[r(\d+)\+#(0x[0-9a-f]+|\d+)\]",x)
    if op in ("movbz","movbs"):
        low=0xc0 if op=="movbz" else 0xd0
        if isreg(dst):
            n=reg_index(dst,False)
            if isreg(src):return (low|(reg_index(src,True)<<12)|(n<<8),)
            if ismem(src):return (low|2|((0xf0+n)<<8),int(src,16))
        if ismem(dst) and isreg(src):
            return (low|5|((0xf0+reg_index(src,True))<<8),int(dst,16))
        return None
    if isreg(dst):
        n=reg_index(dst,byte)
        if isreg(src):return (0xf0|byte|(n<<12)|(reg_index(src,byte)<<8),)
        if src.startswith("#"):
            v=int(src[1:],0)
            if not src.startswith("#0x") and v<16:return (0xe0|byte|(v<<12)|(n<<8),)
            return (0xe6|byte|((0xf0+n)<<8),v)
        if ismem(src):return (0xf2|byte|((0xf0+n)<<8),int(src,16))
        q=ptr(src)
        if q and not q[1]:return ((0x98 if q[3] else 0xa8)|byte|(n<<12)|(int(q[2])<<8),)
        d=disp(src)
        if d:return ((0xf4 if byte else 0xd4)|(n<<12)|(int(d[1])<<8),int(d[2],0))
    if isreg(src):
        n=reg_index(src,byte)
        if ismem(dst):return (0xf6|byte|((0xf0+n)<<8),int(dst,16))
        q=ptr(dst)
        if q and not q[3]:return ((0x88 if q[1] else 0xb8)|byte|(n<<12)|(int(q[2])<<8),)
        d=disp(dst)
        if d:return ((0xe4 if byte else 0xc4)|(n<<12)|(int(d[1])<<8),int(d[2],0))
    q=ptr(dst);r=ptr(src)
    if q and r and not q[1] and not r[1] and not(q[3] and r[3]):
        low=0xd8 if q[3] else (0xe8 if r[3] else 0xc8)
        return (low|byte|(int(q[2])<<12)|(int(r[2])<<8),)
    if q and not q[1] and not q[3] and ismem(src):
        return ((0xa4 if byte else 0x84)|(int(q[2])<<8),int(src,16))
    if r and not r[1] and not r[3] and ismem(dst):
        return ((0xb4 if byte else 0x94)|(int(r[2])<<8),int(dst,16))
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
        if inst is not None and exp[26]==0 and exp[27]==0:
            assert all(i<17 or 28<=i<44 or 60<=i<76 for i in g[1::2]),"Unexpected state change"
            selected.append((case,name,inst,st,exp))
        case+=1
    assert case==len(gold) and len(selected)>250,(case,len(gold),len(selected))
    return h1,selected

def run(binary,board,corpus,golden):
    h,cases=load_cases(corpus,golden)
    rep={"corpus_hash":h,"source":"siemens-mobile-hacks/egold-dev physical C60, pinned revision",
         "subset":"single MOV/MOVB/MOVBZ/MOVBS register, immediate, direct, indirect, pre/post and displacement; GPR, PSW, internal and external memory windows; trap cases excluded",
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
                def bit_read():
                    return list(struct.unpack("<16H",bytes.fromhex(t("read 0xfd00 0x20").split()[1][2:])))
                for idx,name,inst,inputs,expected in cases:
                    for i in range(4):reg(0x12+i,inputs[20+i])
                    t("write 0xfd00 0x20 0x"+struct.pack("<16H",*inputs[28:44]).hex())
                    t("write 0xfc00 0x20 0x"+struct.pack("<16H",*inputs[:16]).hex())
                    t("write 0x1dfff0 0x20 0x"+struct.pack("<16H",*inputs[60:76]).hex())
                    code=addresses[inst]
                    reg(0x11,inputs[16]);reg(0x10,code,4)
                    if rep["executed"]==0:
                        before,pc=snapshot()
                        assert before==inputs[:17] and pc==code,("initialization mismatch",before,inputs[:17],pc)
                        assert ext_read()==inputs[60:76],"External memory fixture mismatch"
                        assert bit_read()==inputs[28:44],"Internal memory fixture mismatch"
                    stop=rsp(gs,"s")
                    got,pc=snapshot()
                    ext_actual=ext_read();bit_actual=bit_read()
                    expected_gpr=expected[:16]+[expected[16]&0x1f]
                    ok=got==expected_gpr and ext_actual==expected[60:76] and bit_actual==expected[28:44] and pc==code+2*len(inst)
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
                              "bit_diffs":[[i,e,v] for i,(e,v) in enumerate(zip(expected[28:44],bit_actual)) if e!=v],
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
