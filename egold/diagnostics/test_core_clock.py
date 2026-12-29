#!/usr/bin/env python3
"""Synthetic comparison with physical egold-dev clock and CPU timing tests.
Pinned reference 36b50f198be6b5c96657ab8e8f015e04610c241f:
unit/clock/test.c expects core divider /2 doubles elapsed GPT ticks;
unit/cpu-timing/test.c expects 2 oscillator clocks/NOP on SRAM, 4 external
with 2 wait states. No phone image, identity, network or watchdog changes.
"""
import argparse,json,pathlib,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest,rsp,N,bitop

NOP_COUNT=4096

def verify(binary,board,kind,divider,vcpu_timers=False):
    report={"synthetic":True,"memory":kind,"core_divider":divider,"vcpu_timers":vcpu_timers}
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
                gs.settimeout(15);q=QMP(qs);t=qtest(ts)
                def reg(i,v,n=2):assert rsp(gs,f"P{i:x}="+v.to_bytes(n,"little").hex())=="OK"
                def get(i):return int.from_bytes(bytes.fromhex(rsp(gs,f"p{i:x}")),"little")
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                # CS1 low 4MiB, 16-bit bus, MCTC=13 (2 wait states),
                # RWDC and MTTC enabled so no additional turnaround clocks.
                ww(0xfe18,0x000a);ww(0xff14,0x04bd);reg(0x21,0x9680)
                reg(0x15,3);reg(0x19,0xfa00);reg(0x1a,0xfd60)
                reg(0x1b,0xf600);reg(0x1c,0xfdfe);reg(0x11,0)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf);ww(0xefda,0x0200)
                ww(0xefd0,0x100 if divider==2 else 0)
                report["core_selection"]=rw(0xefd0)&0x700
                report["gpt_selection"]=rw(0xefda)&0x200
                assert report["core_selection"]==(0x100 if divider==2 else 0)
                assert report["gpt_selection"]==0x200
                start=0x40000 if kind=="onchip" else 0x60000
                # The guest itself starts and stops T6; no host socket/GDB interval is measured.
                words=bitop(0xff48,6,True)+N*NOP_COUNT+bitop(0xff48,6,False)
                data=b"".join(w.to_bytes(2,"little") for w in words+N)
                for idx in range(0,len(data),512):
                    part=data[idx:idx+512]
                    assert t(f"write 0x{start+idx:x} {len(part)} 0x{part.hex()}")=="OK"
                end=start+len(words)*2
                assert rw(start)==words[0] and rw(end)==N[0]
                reg(0x10,start,4);assert rsp(gs,f"Z0,{end:x},2")=="OK"
                # T6 independent fastest reference: oscillator divided by 2.
                # Guest stops it before breakpoint, avoiding debugger warps.
                ww(0xff48,0);ww(0xfe48,0);ww(0xff48,0x0800)
                rsp(gs,"c")
                if get(0x10)!=end:raise RuntimeError("fixture did not retire")
                report["t6_ticks"]=rw(0xfe48)
                report["oscillator_clocks_per_nop"]=2*report["t6_ticks"]/NOP_COUNT
                report["expected_clocks_per_nop"]=(2 if kind=="onchip" else 4)*divider
                report["measured_ok"]=report["t6_ticks"]>0
                report["reference_match"]=abs(report["oscillator_clocks_per_nop"]-report["expected_clocks_per_nop"])<=0.2
                try:q.call("quit")
                except (ConnectionResetError,EOFError):
                    if p.wait(timeout=5)!=0:raise
        except Exception as e:report["harness_error"]=repr(e);report["measured_ok"]=False
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);report["log_tail"]=log.read()[-500:].decode(errors="replace")
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);p.add_argument("--vcpu-timers",action="store_true");a=p.parse_args()
    rows=[verify(a.qemu,a.board,k,d,a.vcpu_timers) for k,d in (("onchip",1),("onchip",2),("external",1))]
    result={"cases":rows,"pass":all(x.get("measured_ok") and (x.get("reference_match") or (a.vcpu_timers and x["memory"]=="external")) for x in rows)}
    if a.vcpu_timers:
        result["external_bus_reference_required"]=False # upstream documents bus fetch timing not implemented
    s=json.dumps(result,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert result["pass"],"Core/bus timing differs from physical reference or harness failed"
