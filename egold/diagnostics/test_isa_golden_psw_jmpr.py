#!/usr/bin/env python3
"""128 public physical C60 adjacent PSW-write/JMPR comparisons.
Original public synthetic branch paths are compared at either exit using continuous TCG.
No phone firmware or device-specific data is involved.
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

# Reuse the already validated MOV and ALU encodings.
from test_isa_golden_move import encode as encode_move
from test_isa_golden_rr import encode as encode_alu

# Exact layout of the public adjacent.pl JMPR case:
# MOV R5,#0116; MOV PSW,R7; NOP; MOV PSW,R6; JMPR cc,taken;
# ADD R15,#1; then the two exits at offsets 0112 and 0116.
# Stop at the exit instructions rather than executing harness-specific JMPS.
CONDS="cc_uc cc_net cc_z cc_nz cc_v cc_nv cc_n cc_nn cc_c cc_nc cc_sgt cc_sle cc_slt cc_sge cc_ugt cc_ule".split()
def encode_sequence(name):
    m=re.fullmatch(r"mov psw, r6; jmpr (cc_[a-z]+), \{taken\}",name)
    if not m:return None
    cond=CONDS.index(m[1])
    # MOV mem,reg writes the documented PSW SFR FF10 using GPR source.
    # Endpoint self-loops are synthetic; they are never executed on success.
    return (0xf5e6,0x0116,0xf7f6,0xff10,0x00cc,0xf6f6,0xff10,
            0x030d|(cond<<4),0xf108,0xff0d,0x00cc,0xff0d)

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
    codes={int(m[1]):m[2].lower() for m in re.finditer(r'^\.Lname_(\d+):\s*\n\s*\.asciz "([^"]+)"',corpus,re.M)}
    pos=0;case=0;selected=[]
    while pos<len(w):
        ci,count=w[pos:pos+2];pos+=2
        st=base.copy();updates(st,w[pos:pos+count*2]);pos+=count*2
        g=gold[case];assert len(g)==1+g[0]*2
        exp=st.copy();updates(exp,g[1:])
        name=codes.get(ci,"")
        inst=encode_sequence(name)
        if inst is not None and exp[26] in (0,1) and exp[27]==0:
            assert all(i<17 or i==26 or 20<=i<24 or 28<=i<44 or 60<=i<76 for i in g[1::2]),"Unexpected state change"
            assert exp[5]==0x0116 and st[7]==(st[6]^0x1f),"Unexpected physical fixture layout"
            selected.append((case,name,inst,st,exp))
        case+=1
    assert case==len(gold) and len(selected)==128,(case,len(gold),len(selected))
    return h1,selected

def run_case(binary,board,h,case):
    cases=[case]
    rep={"corpus_hash":h,"source":"siemens-mobile-hacks/egold-dev physical C60, pinned revision",
         "subset":"128 MOV PSW / JMPR cases; independent process, GPR/PSW/DPP, memory and path",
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
                    raw=bytes.fromhex(rsp(gs,"g")[:92])
                    regs=list(struct.unpack("<16H",raw[:32]))
                    pc=struct.unpack("<I",raw[32:36])[0]
                    psw=struct.unpack("<H",raw[36:38])[0]
                    return regs+[psw&0x1f]+list(struct.unpack("<4H",raw[38:46])),pc
                # Keep each sequence in the original corpus code segment,
                # separate from data. Configure documented external mirror first.
                t("writew 0xfe18 0x000a");t("writew 0xff14 0x0480")
                reg(0x21,0x1680)
                reg(0x12,0x77);reg(0x13,0x78);reg(0x14,0x78);reg(0x15,3)
                addresses={};cursor=0x1c0100
                for idx,_,inst,_,_ in cases:
                    addresses[idx]=cursor
                    for i,word in enumerate(inst):t(f"writew 0x{cursor+2*i:x} 0x{word:x}")
                    t(f"writew 0x{cursor+2*len(inst):x} 0xff0d") # synthetic self-loop; host timeout bounds a missed breakpoint
                    cursor+=2*len(inst)+4
                assert cursor<0x1d0000
                reg(0x19,0xfc00);reg(0x1a,0xfb00)
                def ext_read():
                    return list(struct.unpack("<16H",bytes.fromhex(t("read 0x1dfff0 0x20").split()[1][2:])))
                def bit_read():
                    return list(struct.unpack("<16H",bytes.fromhex(t("read 0xfd00 0x20").split()[1][2:])))
                for idx,name,inst,inputs,expected in cases:
                    rep["active_case"]=idx
                    rep["stage"]="setup"
                    for i in range(4):reg(0x12+i,inputs[20+i])
                    t("write 0xfd00 0x20 0x"+struct.pack("<16H",*inputs[28:44]).hex())
                    t("write 0xfc00 0x20 0x"+struct.pack("<16H",*inputs[:16]).hex())
                    t("write 0x1dfff0 0x20 0x"+struct.pack("<16H",*inputs[60:76]).hex())
                    code=addresses[idx]
                    reg(0x11,inputs[16]);reg(0x10,code,4)
                    before,pc=snapshot()
                    assert before==inputs[:16]+[inputs[16]&0x1f]+inputs[20:24] and pc==code,"Synthetic initialization mismatch"
                    if rep["executed"]==0:
                        assert ext_read()==inputs[60:76],"External memory fixture mismatch"
                        assert bit_read()==inputs[28:44],"Internal memory fixture mismatch"
                    fall,taken=code+0x12,code+0x16
                    goal=taken if expected[26]==1 else fall
                    rep["stage"]="breakpoint"
                    for target in (fall,taken):
                        assert rsp(gs,f"Z0,{target:x},2")=="OK","Cannot set endpoint breakpoint"
                    rep["stage"]="continuous execution"
                    stop=rsp(gs,"c")
                    assert stop.startswith(("T","S")),("Unexpected GDB stop",stop[:16])
                    rep["stage"]="remove breakpoint"
                    for target in (fall,taken):
                        assert rsp(gs,f"z0,{target:x},2")=="OK","Cannot remove endpoint breakpoint"
                    rep["stage"]="comparison"
                    got,pc=snapshot()
                    ext_actual=ext_read();bit_actual=bit_read()
                    expected_gpr=expected[:16]+[expected[16]&0x1f]+expected[20:24]
                    ok=got==expected_gpr and ext_actual==expected[60:76] and bit_actual==expected[28:44] and pc==goal
                    key=name.split("; ")[1].split()[1].rstrip(",")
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
                              "pc":pc,"expected_pc":goal,"stop":stop[:16]})
                rep.pop("active_case",None);rep.pop("stage",None)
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

def run(binary,board,corpus,golden):
    h,cases=load_cases(corpus,golden)
    report={"corpus_hash":h,"source":"siemens-mobile-hacks/egold-dev physical C60, pinned revision",
            "subset":"128 public PSW/JMPR cases; independent emulator process per case",
            "selected":len(cases),"executed":0,"failed":0,"by_instruction":{},"examples":[]}
    # A previous one-process harness stopped correctly once but timed out on
    # continue after its second reinitialization. Isolate every synthetic case.
    for case in cases:
        result=run_case(binary,board,h,case)
        report["executed"]+=result["executed"]
        report["failed"]+=result["failed"]
        for name,counts in result["by_instruction"].items():
            total=report["by_instruction"].setdefault(name,{"passed":0,"failed":0})
            for k in total:total[k]+=counts[k]
        report["examples"].extend(result["examples"][:max(0,16-len(report["examples"]))])
        if result.get("harness_error") or result["executed"]!=1:
            report["harness_error"]=result.get("harness_error","case did not finish")
            report["active_case"]=case[0]
            report["stage"]=result.get("stage")
            break
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    p.add_argument("corpus",type=pathlib.Path);p.add_argument("golden",type=pathlib.Path)
    p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    r=run(a.qemu,a.board,a.corpus,a.golden)
    text=json.dumps(r,indent=2);a.report.write_text(text+"\n",encoding="utf-8");print(text)
    assert r["executed"]==r["selected"] and not r.get("harness_error") and not r["failed"],"Physical golden subset failed"
