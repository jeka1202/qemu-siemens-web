#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate separated voice-input and RX-buffer consumption counters on synthetic data.
No handset image or fabricated ADC samples. The existing disconnected RX writes remain zero.
"""
from pathlib import Path
import argparse,json,os,re,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest
from test_measured_oak_qemu import check_rom

def run(binary,board,prom,drom):
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-accel","qtest","-display","none","-monitor","none","-serial","none","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
         "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
         "-global","pmb7850-tpu.egold-measured=on",
         "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
         "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
         "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve())]
    out={}
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        debug=Path(d)/"analog.log"
        env=os.environ.copy();env["EGOLD_DSP_ANALOG_OBSERVE"]="1";env["EGOLD_TPU_GROUP_FILTER"]="0"
        proc=subprocess.Popen(cmd+["-d","guest_errors","-D",str(debug)],cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                def advance(ns):
                    word=t(f"clock_step {ns}").split()
                    if len(word)!=2:raise RuntimeError("clock_step unavailable")
                    return int(word[1],0)
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                ww(0xefe0,1);ww(0xefe0,0)
                out["original_rom_startup"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                def submit(command,addr,value=None):
                    ww(0xe800,command);ww(0xe802,addr);ww(0xe804,1)
                    if value is not None:ww(0xe806,value)
                    ww(0xef3a,1);ww(0xf1b2,1);ww(0xf1b2,0)
                    if rw(0xef3e)&1:raise RuntimeError("ROM operation did not complete")
                    return rw(0xe806)
                # Two independent voice read categories; no ADC values invented.
                ww(0xefd4,0);submit(1,0xe572,0)
                out["voice_disabled_read_unchanged"]=submit(4,0xe571)==0
                ww(0xefd4,1)
                out["voice_enabled_read_unchanged"]=submit(4,0xe571)==0
                # Exact PMB7850 synchronization buffer (two words). Once full
                # it becomes inactive, so no circular overwrite occurs.
                ww(0xf016,0x0e03);ww(0xf116,0x048f)
                out["tpu_window_mapped"]=rw(0xe008)==0xaf01
                ww(0xefd4,3)
                submit(1,0xe58b,0x1000);submit(1,0xe58c,0x1002)
                submit(1,0x1000,0x5a5a);submit(1,0x1001,0x5a5a)
                out["initial_word_unmarked"]=submit(4,0x1000)==0x5a5a
                submit(1,0xe581,1)
                ww(0xe060,0);ww(0xe048,1);ww(0xe046,0)
                ww(0xe022,9999)
                # group zero, RXON|SCON at 100, WINDOW_OFF at 250
                for a,v in ((0xe400,0),(0xe402,100),(0xe404,0x8c0),
                            (0xe406,0),(0xe408,250),(0xe40a,0x180)):
                    ww(a,v)
                ww(0xe040,0);ww(0xe042,6);ww(0xe060,3)
                advance(100000);ww(0xe060,0)
                out["sync_buffer_full"]=submit(4,0xe582)==0x1002
                out["receiver_stopped"]=submit(4,0xe581)==0
                out["marked_first_and_repeat_reads"]=submit(4,0x1000)==0 and submit(4,0x1000)==0
                submit(1,0x1001,0x7777)
                out["unread_mark_cleared_by_store"]=submit(4,0x1001)==0x7777
                submit(1,0x1000,0x8888)
                out["read_mark_cleared_by_store"]=submit(4,0x1000)==0x8888
                q.call("quit")
        except Exception as e:
            out["harness_error"]=repr(e)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if "harness_error" in out:
                log.seek(0);out["synthetic_host_log_tail"]=log.read()[-2000:].decode(errors="replace")
            cats={}
            for m in re.finditer(r"egold-dsp-analog ns=-?\d+ category=([0-6]) count=(\d+)",debug.read_text(errors="replace") if debug.exists() else ""):
                k,n=map(int,m.groups());cats[k]=max(cats.get(k,0),n)
            print("Synthetic analog categories:",json.dumps(cats))
            out["exact_voice_vs_rx_consumption"]=cats=={0:1,1:1,2:2,3:2,4:1,5:1,6:1}
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"Analog consumption observer fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    a=p.parse_args()
    check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data)
