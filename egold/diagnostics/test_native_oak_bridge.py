#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""A live QEMU host and native Oak program use the same XBUS backing RAM.

This is a synthetic fixture. It supplies its own documented instruction words,
explicit DSP-side mapping and bounded execution; no handset flash is fetched.
"""
import argparse,json,pathlib,struct,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest

def run(binary,board,mode):
    out={"mode":mode,"checks":{}}
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-qtest-log","NUL" if __import__("os").name=="nt" else "/dev/null"]
    with tempfile.TemporaryDirectory() as d,(pathlib.Path(d)/"log").open("w+b") as log:
        if mode!="default":
            # LPG, MOV memory->A0L, ADD, store, load command overlay, ADD,
            # store overlay, BR 0. Repetition is driven by fresh host pulses.
            words=[0x0420,0x7210,0xc601,0x3811,0x7203,0xc602,0x3803,0x4180,0] if mode=="execute" else [0x0020]
            program=pathlib.Path(d)/"oak-test.bin"
            program.write_bytes(struct.pack("<"+"H"*len(words),*words))
            cmd+=["-global","pmb7850-mailbox.egold-oak-program="+str(program),
                  "-global","pmb7850-mailbox.egold-oak-shared-base=8192",
                  "-global","pmb7850-mailbox.egold-oak-step-limit=8"]
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def check(name,a,b):out["checks"][name]={"actual":a,"expected":b,"pass":a==b}
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                for n,(x,c) in enumerate(((41,0x1234),(1234,0x2222))):
                    prefix=str(n)
                    ww(0xe820,x);ww(0xe822,0x55aa);ww(0xe806,c)
                    check(prefix+" host input",rw(0xe820),x)
                    check(prefix+" overlay before",rw(0xe806),c)
                    check(prefix+" output before",rw(0xe822),0x55aa)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    check(prefix+" output after",rw(0xe822),x+1 if mode=="execute" else 0x55aa)
                    check(prefix+" overlay after",rw(0xe806),c+2 if mode=="execute" else c)
                    check(prefix+" input preserved",rw(0xe820),x)
                q.call("quit")
        except Exception as e:out["harness_error"]=repr(e)
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            log.seek(0);out["synthetic_log_tail"]=log.read()[-1500:].decode(errors="replace")
    out["pass"]=bool(out["checks"]) and all(c["pass"] for c in out["checks"].values()) and "harness_error" not in out
    return out

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path);a=p.parse_args()
    result=[run(a.qemu,a.board,m) for m in ("default","execute","fault")]
    print(json.dumps(result,indent=2))
    assert all(r["pass"] for r in result),"QEMU native Oak bridge fixture failed"
