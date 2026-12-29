#!/usr/bin/env python3
"""Selected independent PEC semantics from egold-dev/unit/pec/test.c.
No handset firmware; execute synthetic request/handler sequences under TCG.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,mov_imm,mov_out,bitop,add_imm,N,RETI,control,ic

EOPIC=0xf180
PECISNC=0xffa8
PECC0=0xfec0
PECSN0=0xfed0
SRC=0xf700
DST=0xf710
SRC_IRQ=ic(0)
def run(binary,board,kind):
    # F500 mirrors FD00 on real C166S; result data must not overwrite handlers.
    out={"case":kind,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}","-icount","shift=7,align=off,sleep=off"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                gs.settimeout(12)
                q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def program(a,words):
                    for i,w in enumerate(words):ww(a+2*i,w)
                    assert all(rw(a+2*i)==w for i,w in enumerate(words))
                def check(label,a,b):out["checks"][label]={"actual":a,"expected":b,"pass":a==b}
                def channel(i,src,dst,ctrl):
                    ww(PECSN0+2*i,0)
                    ww(0xfce0+4*i,src)
                    ww(0xfce2+4*i,dst)
                    ww(PECC0+2*i,ctrl)
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                for i in range(4):ww(SRC+2*i,0x1102+i*0x1111);ww(DST+2*i,0xffff)
                ww(SRC_IRQ,control(14));ww(EOPIC,control(5));ww(PECISNC,0)
                program(4*16,(0x00fa,0xf500));program(4*76,(0x00fa,0xf520))
                program(0xf500,add_imm(6,1)+RETI);program(0xf520,add_imm(7,1)+RETI)
                raise_req=bitop(SRC_IRQ,7,True)+N*24
                main=mov_imm(6,0)+mov_imm(7,0)+bitop(0xff10,11,True)+N*8
                if kind=="count":
                    channel(0,SRC,DST,0x0202)
                    main+=raise_req+mov_out(6,0xf740)+raise_req+mov_out(6,0xf742)+raise_req
                elif kind=="end_enabled":
                    channel(0,SRC,DST,0x4001);ww(PECISNC,1)
                    main+=raise_req
                elif kind in ("end_late_enable","end_late_then_new"):
                    channel(0,SRC,DST,0x4001)
                    main+=raise_req+mov_out(7,0xf740)+bitop(PECISNC,0,True)+N*32
                    if kind=="end_late_then_new":
                        reg(4,0x4001)
                        main+=mov_out(7,0xf742)+bitop(PECISNC,1,False)+mov_out(4,PECC0)+raise_req
                elif kind=="linked":
                    channel(0,SRC,DST,0x4a02);channel(1,SRC+4,DST+4,0x4a02);ww(PECISNC,5)
                    main+=raise_req*2+mov_out(7,0xf740)+raise_req*2+mov_out(7,0xf742)+raise_req
                elif kind=="endless":
                    channel(0,SRC,DST,0x02ff)
                    main+=raise_req*2
                else:raise ValueError(kind)
                main+=bitop(0xff10,11,False)+N*3
                start=0xf300;end=start+2*len(main);program(start,main+N);reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK";out["stop"]=rsp(gs,"c")[:32]
                check("main retired",get(0x10),end)
                check("stack restored",get(0x1a),0xfd60)
                dest=[rw(DST+2*i) for i in range(4)]
                flags=rw(PECISNC);cc0=rw(PECC0);cc1=rw(PECC0+2)
                out["observed"]={"destination":dest,"source_interrupts":get(6),"end_interrupts":get(7),"flags":flags,"control0":cc0,"control1":cc1}
                check("source request cleared",rw(SRC_IRQ)&0x80,0)
                if kind=="count":
                    check("first transfer has no IRQ",rw(0xf740),0);check("last transfer calls IRQ",rw(0xf742),1)
                    check("count zero next request ordinary",get(6),2)
                    check("two words and no third transfer",dest,[0x1102,0x1102,0xffff,0xffff])
                    check("count zero",cc0&0xff,0)
                elif kind=="end_enabled":
                    check("end request replaces source IRQ",get(6),0);check("one end IRQ",get(7),1)
                    check("end flag and enable",flags&3,3);check("word copied",dest[0],0x1102)
                elif kind in ("end_late_enable","end_late_then_new"):
                    check("no interrupt while subnode disabled",rw(0xf740),0)
                    check("late enable does not revive old end",get(7) if kind=="end_late_enable" else rw(0xf742),0)
                    if kind=="end_late_then_new":
                        check("fresh completion after flag clear raises IRQ",get(7),1)
                    check("end flag retained",flags&3,3);check("word copied",dest[0],0x1102)
                elif kind=="linked":
                    check("first block end IRQ",rw(0xf740),1);check("second block end IRQ",rw(0xf742),2)
                    check("ordinary IRQ after both",get(6),1);check("linked copies",dest,[0x1102,0x1102,0x3324,0x3324])
                    check("link bits cleared",(cc0|cc1)&0x800,0)
                elif kind=="endless":
                    check("endless count stays FF",cc0&0xff,0xff);check("two words",dest[:2],[0x1102,0x1102]);check("no interrupt",get(6),0)
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["log_tail"]=log.read()[-500:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,k) for k in ("count","end_enabled","end_late_enable","end_late_then_new","linked","endless")]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"PEC physical expectations failed"
