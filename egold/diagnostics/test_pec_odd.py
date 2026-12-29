#!/usr/bin/env python3
"""C166S PEC odd-word hardware test, based on egold-dev unit/pec/test.c.
Only independent synthetic data and handler instructions. The physical test
expects class-B ILLOPA, actual transfer to the even destination, and recovery.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import (QMP,connect_tcp,port,qtest,rsp,mov_imm,mov_out,
    bitop,add_imm,mov_in,N,RETI,control,ic)

def run(binary,board,kind):
    # F500 mirrors FD00 on real C166S; result data must not overwrite handlers.
    out={"case":kind,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none","-d","int",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                gs.settimeout(4);q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def program(a,words):
                    for i,w in enumerate(words):ww(a+2*i,w)
                    assert all(rw(a+2*i)==w for i,w in enumerate(words))
                def check(label,a,b):out["checks"][label]={"actual":a,"expected":b,"pass":a==b}
                src,dst,tfr,trap=0xf700,0xf710,0xffac,0xf540
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                ww(src,0x1102);ww(src+2,0x2213);ww(dst,0xffff);ww(dst+2,0xabcd)
                ww(tfr,0);ww(ic(0),control(14));ww(0xffa8,0)
                ww(0xfed0,0)
                ww(0xfce0,src+(kind in ("odd_source","odd_byte")))
                ww(0xfce2,dst+(kind in ("odd_target","odd_target_partial","odd_target_eop","odd_byte")))
                ww(0xfec0,0x101 if kind=="odd_byte" else 2 if kind=="odd_target_partial" else 0x4001 if kind=="odd_target_eop" else 1)
                program(4*16,(0x00fa,0xf500));program(0xf500,add_imm(6,1)+RETI)
                program(4*10,(0x00fa,trap))
                ww(0xf740,0xbeef)
                program(trap,add_imm(7,1)+mov_in(4,tfr)+mov_out(4,0xf740)+mov_out(5,tfr)+RETI)
                main=mov_imm(5,0)+mov_imm(6,0)+mov_imm(7,0)+bitop(0xff10,11,True)+N*8
                main+=bitop(ic(0),7,True)+N*24+bitop(0xff10,11,False)+N*3
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                # Run through the complete handler under normal TCG, not stopping
                # at a trap entry. Record the actual TFR in guest synthetic RAM.
                try:
                    out["run_stop"]=rsp(gs,"c")[:32]
                except TimeoutError as e:
                    out["run_timeout"]=repr(e)
                    qs.settimeout(4);ts.settimeout(4)
                    try:
                        q.call("stop")
                        out["timeout_observation"]={"registers":q.hmp("info registers")[-3000:],
                            "saved_tfr":rw(0xf740),"tfr":rw(tfr),"word":rw(dst),
                            "count":rw(0xfec0)&0xff,"request_pending":bool(rw(ic(0))&0x80)}
                    except Exception as ex:out["timeout_snapshot_error"]=repr(ex)
                    raise
                pc=get(0x10);flags=rw(tfr);word=rw(dst)
                odd=kind in ("odd_source","odd_target","odd_target_partial","odd_target_eop")
                check("handler captured ILLOPA or stayed untouched",rw(0xf740),4 if odd else 0xbeef)
                check("handler cleared TFR",flags,0)
                if kind!="odd_source":
                    # Physical corpus asserts word at even destination for odd target.
                    check("destination data",word,0x11ff if kind=="odd_byte" else 0x1102)
                check("adjacent destination word unaffected",rw(dst+2),0xabcd)
                check("returns from single trap to main",pc,end)
                check("physical trap invocation count",get(7),1 if odd else 0)
                check("stack restored",get(0x1a),0xfd60)
                if pc==end:
                    # Derived count/request invariants: exactly one transfer,
                    # with the same completion policy as an aligned move.
                    check("count consumed exactly once",rw(0xfec0)&0xff,1 if kind=="odd_target_partial" else 0)
                    check("source request cleared",rw(ic(0))&0x80,0)
                    check("normal final IRQ policy",get(6),0 if kind in ("odd_target_partial","odd_target_eop") else 1)
                    if kind=="odd_target_eop":
                        check("end flag retained with EOP disabled",rw(0xffa8)&3,2)
                out["final_observed"]={"pc":pc,"tfr":rw(tfr),"destination_word":rw(dst),
                    "count":rw(0xfec0)&0xff,"request_pending":bool(rw(ic(0))&0x80),"source_irqs":get(6)}
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["log_tail"]=log.read()[-1500:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,k) for k in ("even_word","odd_source","odd_target","odd_byte","odd_target_partial","odd_target_eop")]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"PEC odd-access physical expectations failed"
