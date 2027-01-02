#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise measured DSP module clock classes using public original ROM and synthetic commands."""
from pathlib import Path
import argparse,json,os,re,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom,pwords,dwords,documented,measured_modules):
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-accel","qtest","-display","none","-monitor","none","-serial","none","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
         "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
         "-global","pmb7850-mailbox.egold-oak-paced=on",
         "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
         "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve())]
    out={}
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        category_log=Path(d)/"clock-categories.log"
        env=os.environ.copy();env["EGOLD_DSP_PLL_DOCUMENTED"]=str(int(documented));env["EGOLD_DSP_PLL_OBSERVE"]="1";env["EGOLD_DSP_PLL_MEASURED_MODULES"]=str(int(measured_modules));env["EGOLD_DSP_PLL_MODULE_OBSERVE"]="1"
        proc=subprocess.Popen(cmd+["-d","guest_errors","-D",str(category_log)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def step(ns):return int(t(f"clock_step {ns}").split()[1],0)
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                ww(0xef3c,0xffff);ww(0xe800,0);ww(0xe802,0)
                ww(0xefe0,1);step(10000)
                out["held_reset_no_execution"]=rw(0xe800)==0 and rw(0xe802)==0
                ww(0xefe0,0)
                out["release_not_instant"]=rw(0xe800)==0
                step(500000)
                out["original_version_written"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                def submit(command,addr,count):
                    ww(0xe800,command);ww(0xe802,addr);ww(0xe804,count)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    pending=bool(rw(0xef3e)&1)
                    step(500000)
                    completed=not bool(rw(0xef3e)&1)
                    return pending,completed,[rw(0xe806+2*i) for i in range(count)]
                for label,core,control in (
                    ("osc_normal",0,0),("pll_normal",3,0),
                    ("pll_slow",3,0x8000),("osc_slow",0,0x8000),
                ):
                    ww(0xefd0,core);ww(0xefe0,control)
                    out[label+"_readback"]=rw(0xefd0)&3==core and rw(0xefe0)&0x8000==control
                    pending,done,data=submit(3,0x1000,3)
                    out[label+"_pread"]=pending and done and data==list(pwords[:3])
                    pending,done,data=submit(4,0x4000,3)
                    out[label+"_dread"]=pending and done and data==list(dwords[:3])
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if "harness_error" in out:
                log.seek(0);out["synthetic_host_log_tail"]=log.read()[-2000:].decode(errors="replace")
        seen=set();module_seen=set()
        if category_log.is_file():
            for line in category_log.read_text(errors="replace").splitlines():
                m=re.fullmatch(r"egold-dsp-pll-rate ns=-?\d+ mode=([0-3]) hz=(\d+) documented=([01]) count=\d+",line)
                if m:seen.add(tuple(map(int,m.groups())))
                m=re.fullmatch(r"egold-dsp-module-rate ns=-?\d+ mode=([0-3]) div1=([01]) hz=(\d+) measured=([01]) count=\d+",line)
                if m:module_seen.add(tuple(map(int,m.groups())))
        expected={(0,26000000,int(documented)),(1,13000000,int(documented)),
                  (2,104000000 if documented else 78000000,int(documented)),
                  (3,78000000 if documented else 39000000,int(documented))}
        out["exact_core_rate_classes"]=seen==expected
        module_expected={(0,0,26000000,int(measured_modules)),(1,0,17333333,int(measured_modules)),
                         (2,0,104000000 if measured_modules else 78000000,int(measured_modules)),
                         (3,0,104000000 if measured_modules else 52000000,int(measured_modules))}
        # The register is configured with DIV2 in all the four measured cases.
        out["exact_module_rate_classes"]=module_expected <= module_seen and all(
            x in module_expected for x in module_seen if x[1]==0)
        print("Synthetic DSP module rate classes:",json.dumps(sorted(module_seen)))
        print("Synthetic DSP core rate classes:",json.dumps(sorted(seen)))
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Documented paced PLL core rate fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    pw=check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    dw=check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    for measured in (False,True):run(a.qemu,a.board,a.program,a.data,pw,dw,True,measured)
