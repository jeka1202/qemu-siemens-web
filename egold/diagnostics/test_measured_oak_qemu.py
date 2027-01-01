#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the public, exact Mask ROM in the actual compiled QEMU device.
No handset image or copied ROM bytes are emitted. Physical C60 test basis:
egold-dev f9381964 unit/dsp/memory.c + dsp-hw.c.
"""
from pathlib import Path
import argparse,hashlib,json,os,re,struct,subprocess,tempfile
from test_itc_physical import QMP,connect_tcp,port,qtest

def check_rom(p,n,digest):
    b=p.read_bytes()
    if len(b)!=n*2 or hashlib.sha256(b).hexdigest()!=digest:raise ValueError("ROM mismatch")
    return struct.unpack("<"+"H"*n,b)

def run(binary,board,prom,drom,pwords,dwords,ack_observe=False):
    ports=set()
    while len(ports)<2:ports.add(port())
    qp,tp=ports
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-serial","none","-S","-nic","none",
         "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
         "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off","-qtest-log","NUL" if os.name=="nt" else "/dev/null",
         "-global","pmb7850-tpu.egold-measured=on",
         "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
         "-global","pmb7850-mailbox.egold-oak-program="+str(prom.resolve()),
         "-global","pmb7850-mailbox.egold-oak-data="+str(drom.resolve())]
    sim=os.environ.get("EGOLD_NO_CARD_SIM")=="1"
    if sim:cmd+=["-global","pmb7850-sim.egold-no-card=on"]
    result={}
    with tempfile.TemporaryDirectory() as d,(Path(d)/"log").open("w+b") as log:
        categories=Path(d)/"categories.log"
        env=os.environ.copy();env.pop("EGOLD_OAK_ACK_OBSERVE",None)
        if ack_observe:
            env["EGOLD_OAK_ACK_OBSERVE"]="1"
            cmd.extend(["-d","guest_errors","-D",str(categories)])
        p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts:
                q=QMP(qs);t=qtest(ts)
                def rw(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                def ww(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                ww(0xf018,0x0e82);ww(0xf118,0x14bf)
                ww(0xf014,0x0ef0);ww(0xf114,0x14bf)
                # Physical CAPCOM compare.c software writes, both units.
                # Stopped timer comparison is a model-level event; physical
                # completion is delayed by a comparison clock (~5 us bound).
                for i,(t0,cc0,ccm0,ccm1,out,control,ic0,unused) in enumerate((
                    (0xfe50,0xfe80,0xff52,0xff54,0xff5c,0xff50,0xff78,0xff86),
                    (0xf050,0xfe60,0xff22,0xff24,0xff2c,0xff20,0xf160,0xf16e))):
                    ww(control,0);ww(ccm0,0);ww(ccm1,0);ww(out,0)
                    ww(ic0,0);ww(unused,0);ww(cc0,0x100);ww(ccm0,5)
                    ww(t0,0x100);first=bool(rw(ic0)&0x80) and rw(out)==1
                    ww(ic0,0);ww(t0,0x100);second=bool(rw(ic0)&0x80) and rw(out)==0
                    ww(t0,0x200);ww(ic0,0);ww(cc0,0x200)
                    quiet=not bool(rw(ic0)&0x80)
                    ww(ccm0,0);ww(ccm0,5)
                    quiet=quiet and not bool(rw(ic0)&0x80)
                    ww(ccm0,0);ww(ccm1,5<<12);ww(cc0+14,0x300)
                    ww(unused,0);ww(t0,0x300)
                    no_node=not bool(rw(unused)&0x80) and rw(out)==0x80
                    result[f"capcom{i+1}_timer_write_compare"]=first and second and quiet
                    result[f"capcom{i+1}_channel7_no_irq"]=no_node
                    ww(ccm0,0);ww(ccm1,0);ww(out,0);ww(ic0,0);ww(unused,0)
                # Physical TPU XBUS map and measured 15/9-bit fields.
                ww(0xf016,0x0e03);ww(0xf116,0x14bf)
                ww(0xe060,0);ww(0xe022,9999);ww(0xe040,0);ww(0xe042,6)
                ww(0xe046,0);ww(0xe048,1)
                ww(0xe400,0x1234);ww(0xe402,0x5678);ww(0xe7fe,0x9abc)
                result["tpu_xbus_ram"]=rw(0xe400)==0x1234 and rw(0xe402)==0x5678 and rw(0xe7fe)==0x9abc
                result["tpu_config"]=rw(0xe022)==9999 and rw(0xe040)==0 and rw(0xe042)==6 and rw(0xe048)==1
                ww(0xe060,3)
                result["tpu_timer_start"]=rw(0xe060)==3 and 0<=rw(0xe034)<=9999
                ww(0xe060,0)
                result["tpu_timer_stop"]=rw(0xe060)==0
                if sim:
                    result["sim_measured_reset_values"]=rw(0xef64)==0x28 and rw(0xef6a)==0x2580
                    result["sim_no_card"]=not bool(rw(0xef54)&0x10)
                    ww(0xef52,0xff);ww(0xef5e,0x1aa);ww(0xef6c,0x1ff)
                    result["sim_register_widths"]=rw(0xef52)==0x7f and rw(0xef5e)==0xaa and rw(0xef6c)==0xff
                    result["sim_no_fabricated_response"]=rw(0xef5a)==0 and rw(0xef60)==0 and rw(0xef62)==0
                    ww(0xef50,0)
                # Physical host reset sequence, no static startup identity.
                ww(0xef3c,0xffff);ww(0xe800,0);ww(0xe802,0)
                result["shared_writable_before_dsp_reset"]=rw(0xe800)==0 and rw(0xe802)==0
                ww(0xefe0,1);ww(0xefe0,0)
                result["original_rom_startup"]=rw(0xe800)==0x1203 and rw(0xe802)==0xa030
                result["mcs_idle"]=not rw(0xef3e)&1
                def submit(command,addr,count):
                    ww(0xe800,command);ww(0xe802,addr);ww(0xe804,count)
                    ww(0xef3a,1)
                    before=bool(rw(0xef3e)&1)
                    ww(0xf1b2,1);ww(0xf1b2,0)
                    return before and not bool(rw(0xef3e)&1)
                def data(n):return [rw(0xe806+2*i) for i in range(n)]
                result["original_pread"]=submit(3,0x1000,3) and data(3)==list(pwords[:3])
                result["original_dread"]=submit(4,0x4000,3) and data(3)==list(dwords[:3])
                values=[0x2345,0x6789,0xabcd]
                for i,w in enumerate(values):ww(0xe806+2*i,w)
                result["original_dload"]=submit(1,0x20,3)
                for i in range(3):ww(0xe806+2*i,0)
                result["original_ram_readback"]=submit(4,0x20,3) and data(3)==values
                # MCS measured flags are shared state, not fabricated completion.
                ww(0xef3a,0x8010);result["mcs_flags_set"]=rw(0xef3e)&0x8010==0x8010
                ww(0xef3c,0x8010);result["mcs_flags_clear"]=rw(0xef3e)&0x8010==0
                # Physical test bus path: original DLOAD writes DSP XBIU
                # registers, then the callback reads/writes actual MCU IRAM.
                def dwrite(addr,value):
                    ww(0xe806,value)
                    return submit(1,addr,1)
                def dread(addr):
                    if not submit(4,addr,1):return None
                    return data(1)[0]
                ww(0xf600,0x55aa)
                result["xbiu_original_read"]=all([dwrite(0xe591,0xf600),dwrite(0xe592,0),dwrite(0xe590,7)]) and dread(0xe593)==0x55aa
                result["xbiu_original_write"]=dwrite(0xe593,0x1234) and dwrite(0xe590,3) and rw(0xf600)==0x1234
                # Public physical xbiu.c also exercises final MCU shared RAM word.
                ww(0xebfe,0x7788)
                result["xbiu_shared_last_word"]=all([dwrite(0xe591,0xebfe),dwrite(0xe592,0),dwrite(0xe590,7)]) and dread(0xe593)==0x7788
                ctrl=dread(0xe590)
                result["xbiu_transfer_request_cleared"]=ctrl is not None and not bool(ctrl&1)
                if ack_observe:
                    # Classifier exercise only; no assertion of unknown ACK semantics.
                    ww(0xf1b2,0x0010);ww(0xf1b2,0x0100);ww(0xf1b2,0);rw(0xf1b2)
                q.call("quit")
        except Exception as e:result["harness_error"]=type(e).__name__
        finally:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            if "harness_error" in result:
                log.seek(0);result["synthetic_host_log_tail"]=log.read()[-2000:].decode(errors="replace")
        if ack_observe:
            kinds=set()
            if categories.exists():
                for line in categories.read_text(errors="replace").splitlines():
                    m=re.fullmatch(r"egold-oak-ack ns=(-?\d+) kind=([0-4]) count=(\d+)",line)
                    if m:kinds.add(int(m[2]))
            result["ack_register_access_categories"]=kinds==set(range(5))
    print(json.dumps(result,indent=2))
    assert result and all(v is True for v in result.values()),"real DSP ROM QEMU fixture failed"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("qemu","board","program","data"):p.add_argument(n,type=Path)
    p.add_argument("--ack-observe",action="store_true")
    a=p.parse_args()
    pw=check_rom(a.program,0xf000,"736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff")
    dw=check_rom(a.data,0x9000,"f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1")
    run(a.qemu,a.board,a.program,a.data,pw,dw,a.ack_observe)
