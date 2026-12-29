#!/usr/bin/env python3
"""Synthetic ITC latency/nesting comparison against egold-dev unit/itc/test.c.
No phone firmware or physical device. Interrupts execute under normal TCG run,
not debugger single-stepping; all handlers are independent small test code.
"""
import argparse,json,pathlib,subprocess,sys,tempfile
base=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(base/"windows"))
sys.path.insert(0,str(base/"nor"))
from win_smoke import QMP,connect_tcp,port
from test_w30 import qtest
from c60_identity_boot import rsp

def mov_imm(r,v):return (0xe0|(r<<8)|(v<<12),)
def mov_out(r,a):return (0xf6|((0xf0+r)<<8),a)
def mov_in(r,a):return (0xf2|((0xf0+r)<<8),a)
def bitop(a,b,setbit):return (((a>>1)&0xff)<<8|(b<<4)|(0xf if setbit else 0xe),)
def add_imm(r,v):return (0x08|(r<<12)|(v<<8),)
N=(0x00cc,);RETI=(0x00fb,)
def ic(i):return 0xff78+2*i
def control(level,group=0,pending=False):return 0x40|(level<<2)|group|(0x80 if pending else 0)

def run(binary,board,kind,second_level,direct_code=False,vcpu_timers=False,physical_mirror_backing=False,marker_base=0xfd00,main_address=None,handler_address=None,drain_cp_delay=True):
    if marker_base not in (0xfd00,0xf700):raise ValueError("unsupported diagnostic marker page")
    if main_address is not None and main_address not in (0xf800,0xfb00):raise ValueError("unsupported main address")
    if handler_address is not None and handler_address not in (0xf900,0xfc00,0xfc02,0xfc04,0xfc08,0xfc10,0xfc20):raise ValueError("unsupported handler address")
    out={"drain_cp_delay":drain_cp_delay,"marker_base":hex(marker_base),"case":kind,"second_level":second_level,"direct_code":direct_code,"physical_mirror_backing":physical_mirror_backing,"vcpu_timers":vcpu_timers,"checks":{}}
    ports=set()
    while len(ports)<3:ports.add(port())
    qp,tp,gp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-serial","none","-monitor","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL",
         "-gdb",f"tcp:127.0.0.1:{gp}"]
    cmd+=(["-accel","tcg,thread=single,vcpu-timers=on"] if vcpu_timers else ["-icount","shift=7,align=off,sleep=off"])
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
                # PSRAM mapped at zero, 512-word physical system stack.
                ww(0xfe18,0x000a);ww(0xff14,0x0480);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                handler_base=handler_address if handler_address is not None else (0xfc00 if physical_mirror_backing else 0xfa80 if direct_code else 0xf400)
                out['handler_base']=hex(handler_base)
                for i in range(3):
                    ww(ic(i),0)
                    for a in (marker_base,(marker_base+0x10),(marker_base+0x20)):ww(a+2*i,0xbeef)
                    # Native vector addresses from IC16..18. JMPS to local RAM handler.
                    program(4*(16+i),(0x00fa,handler_base+0x40*i))
                out["initial_ic"]=[rw(ic(i)) for i in range(3)]
                saved_handler_words={}
                for i in range(3):
                    code=mov_out(4,marker_base+2*i)+mov_in(5,0xff10)+mov_out(5,(marker_base+0x10)+2*i)+mov_in(5,0xfe12)+mov_out(5,(marker_base+0x20)+2*i)+RETI
                    if kind=="nesting" and i==0:
                        code=mov_imm(6,1)+mov_in(5,0xfe12)+mov_out(5,(marker_base+0x20))+bitop(ic(1),7,True)+N*12+mov_imm(6,2)+RETI
                    if kind=="nesting" and i==1:
                        code=mov_out(6,(marker_base+2))+mov_in(5,0xff10)+mov_out(5,(marker_base+0x12))+mov_in(5,0xfe12)+mov_out(5,(marker_base+0x22))+RETI
                    program(handler_base+0x40*i,code)
                    saved_handler_words.update({handler_base+0x40*i+2*j:w for j,w in enumerate(code)})
                if kind=="latency":
                    for i in range(3):ww(ic(i),control(5,i,True))
                elif kind=="nesting":
                    ww(ic(0),control(5,0,True));ww(ic(1),control(second_level,3,False))
                elif kind in ("single_before","single_after","cancel"):
                    ww(ic(0),control(5,0,kind=="single_before"))
                else:raise ValueError(kind)
                out["pending_before"]=[rw(ic(i)) for i in range(3)]
                main=mov_imm(4,0)+bitop(0xff10,11,True)+add_imm(4,1)*32+bitop(0xff10,11,False)+N*3
                if kind in ("single_after","cancel"):
                    main=mov_imm(4,0)+bitop(0xff10,11,True)+N*8+bitop(ic(0),7,True)
                    if kind=="cancel":main+=bitop(0xff10,11,False)+add_imm(4,1)*32+N*3
                    else:main+=add_imm(4,1)*32+bitop(0xff10,11,False)+N*3
                # Debugger CP write retains the architectural old-bank window.
                # Drain it before the first GPR write can overwrite a handler.
                if drain_cp_delay:main=N*2+main
                start=main_address if main_address is not None else (0xfb00 if physical_mirror_backing else 0xf800 if direct_code else 0xf300)
                out['main_address']=hex(start);end=start+2*len(main)
                program(start,main+N)
                reg(0x10,start,4)
                assert rsp(gs,f"Z0,{end:x},2")=="OK"
                stop=rsp(gs,"c")
                out["stop"]=stop[:32]
                out["pc"]=get(0x10);out["sp"]=get(0x1a);out["psw"]=get(0x11)
                out["entry_counts"]=[rw(marker_base+2*i) for i in range(3)]
                out["handler_psw"]=[rw((marker_base+0x10)+2*i) for i in range(3)]
                out["handler_sp"]=[rw((marker_base+0x20)+2*i) for i in range(3)]
                out["pending_after"]=[rw(ic(i)) for i in range(3)]
                out["handler_code_changes"]=[{"address":hex(addr),"expected":word,"actual":actual}
                    for addr,word in saved_handler_words.items() if (actual:=rw(addr))!=word]
                if drain_cp_delay:
                    check("synthetic handler code remains intact",out["handler_code_changes"],[])
                check("executed all main instructions",out["pc"],end)
                check("main R4 finished",get(4),32)
                check("system stack restored",out["sp"],0xfd60)
                check("core level restored",out["psw"]>>12,0)
                check("pending request status", [x&0x80 for x in out["pending_after"]],[0x80,0,0] if kind=="cancel" else [0,0,0])
                if kind=="latency":
                    check("physical entry counts high group first",out["entry_counts"],[8,6,4])
                    check("physical IRQ entry keeps IEN and raises priority",[(x&0xf800) for x in out["handler_psw"]],[0x5800]*3)
                elif kind=="single_before":
                    check("single pending before IEN (derived four-instruction expectation)",out["entry_counts"][0],4)
                elif kind=="single_after":
                    check("late single request actually handled",out["entry_counts"][0]!=0xbeef,True)
                elif kind=="cancel":
                    check("physical immediate BCLR IEN cancels delivery",out["entry_counts"][0],0xbeef)
                else:
                    check("higher priority interrupts handler; equal or lower waits",out["entry_counts"][1],1 if second_level>5 else 2)
                    check("nested stack depth",out["handler_sp"][1]<out["handler_sp"][0],second_level>5)
                    check("second handler level and IEN",out["handler_psw"][1]&0xf800,(second_level<<12)|0x800)
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["log_tail"]=log.read()[-700:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);p.add_argument("--direct-code",action="store_true");p.add_argument("--vcpu-timers",action="store_true");p.add_argument("--physical-mirror-backing",action="store_true");p.add_argument("--marker-base",type=lambda x:int(x,0),default=0xfd00,choices=(0xfd00,0xf700));p.add_argument("--no-drain-cp-delay",action="store_true");a=p.parse_args()
    result=[run(a.qemu,a.board,k,0,a.direct_code,a.vcpu_timers,a.physical_mirror_backing,a.marker_base,drain_cp_delay=not a.no_drain_cp_delay) for k in ("single_before","single_after","cancel","latency")]+[run(a.qemu,a.board,"nesting",x,a.direct_code,a.vcpu_timers,a.physical_mirror_backing,a.marker_base,drain_cp_delay=not a.no_drain_cp_delay) for x in (6,5,4)]
    s=json.dumps(result,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
    assert all(x["pass"] for x in result),"Interrupt controller physical expectations failed"
