#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Synthetic M58LW064D STS -> existing CAPCOM1 CC6 candidate net.
The board is a QTest fixture, not a real C55/C60 firmware or mux claim.
"""
import argparse,pathlib,sys,subprocess,tempfile,os,json
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/"windows"))
from win_smoke import QMP,connect_tcp,port
from test_j3 import qtest

def run(binary,board):
    out={}
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);cfg=root/"board.toml"
        s=board.read_text(encoding="utf-8")
        assert s.count("[gpio.aliases]")==1 and s.count("[gpio.pull-resistors]")==1
        s=s.replace("[gpio.aliases]",'[gpio.aliases]\nCAPCOM1_CC6B_CANDIDATE = "STS_FIXTURE"',1)
        s=s.replace("[gpio.pull-resistors]","[gpio.pull-resistors]\nSTS_FIXTURE = 1",1)
        cfg.write_text(s+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = { vid = 0x0020, pid = 0x0017, time-min = 1000, time-max = 1000, st-sts = true }
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", "A[0..20]" = "A[1..21]", A21 = "GND", "DQ[0..15]" = "D[0..15]", STS = "STS_FIXTURE" }
""",encoding="utf-8")
        flash=root/"synthetic.bin";image=b"\xff"*(8*1024*1024);flash.write_bytes(image)
        qp,tp=port(),port()
        while qp==tp:tp=port()
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=nor-disk",
             "-blockdev","driver=raw,node-name=nor-disk,read-only=on,file.driver=file,file.filename="+str(flash),
             "-accel","qtest","-display","none","-monitor","none","-serial","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off",
             "-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-qtest-log","NUL" if os.name=="nt" else "/dev/null",
             "-d","guest_errors","-D",str(root/"category.log")]
        env=os.environ.copy()
        env.update(EGOLD_ST_LW064D_T192="0",EGOLD_ST_LW064D_LOCK="0",
                   EGOLD_ST_X16_SIGNATURE="1",EGOLD_C55_CC6_OBSERVE="1")
        duration=256000
        with (root/"qemu.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=log,stderr=log,env=env)
            try:
                with connect_tcp(qp,proc) as qs,connect_tcp(tp,proc) as ts:
                    q=QMP(qs);t=qtest(ts)
                    def write(a,v):t(f"writew 0x{a:x} 0x{v:x}")
                    def read(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                    def step(ns):t(f"clock_step {ns}")
                    def mode(v):write(0xff54,v<<8)
                    def clear():write(0xff84,0)
                    def pending():return bool(read(0xff84)&0x80)
                    def ready(a):return bool(read(a)&0x80)
                    base=0x400000;write(0xff0c,0xc480)
                    def configure(v):
                        write(base,0xb8);write(base,v)
                    def program(a):
                        write(a,0xff);write(a,0xe8);write(a,15)
                        for i in range(16):write(a+2*i,0x1200+i)
                        write(a,0xd0)
                    # Initial high level settles with capture disabled.
                    mode(0);step(5000);clear();mode(1);clear()
                    a=base+0x200;program(a)
                    out["default_busy_no_rising_irq"]=not ready(a) and not pending()
                    step(duration-1)
                    out["default_still_busy"]=not ready(a) and not pending()
                    step(1);step(5000)
                    out["default_ready_rising_irq"]=ready(a) and pending()
                    write(a,0xff)
                    out["default_words_still_correct"]=[read(a+2*i) for i in range(16)]==[0x1200+i for i in range(16)]
                    mode(2);clear()
                    a=base+0x400;program(a)
                    out["default_falling_irq_at_busy"]=not ready(a) and pending()
                    clear();step(duration+5000)
                    out["default_rising_not_selected"]=ready(a) and not pending()
                    # Documented pulse-on-program mode: start has no edge.
                    configure(2);mode(2);clear()
                    a=base+0x600;program(a)
                    out["pulse_mode_busy_without_falling"]=not ready(a) and not pending()
                    step(duration-1)
                    out["pulse_mode_before_completion"]=not ready(a) and not pending()
                    step(1)
                    out["pulse_mode_falling_on_completion"]=ready(a) and pending()
                    mode(1);clear();step(249)
                    out["pulse_still_low_at_249ns"]=not pending()
                    step(1);step(5000)
                    out["pulse_released_rising_irq"]=pending()
                    # Erase-only mode must not pulse for an ordinary program.
                    configure(1);mode(3);clear()
                    a=base+0x800;program(a);step(duration+5000)
                    out["erase_only_no_program_irq"]=ready(a) and not pending()
                    # Invalid documented configuration produces sequence error.
                    configure(4)
                    out["invalid_config_status_error"]=(read(base)&0xb0)==0xb0
                    write(base,0x50)
                    configure(0);mode(1);clear()
                    a=base+0xa00;program(a);step(duration+5000)
                    out["return_to_default_ready_irq"]=ready(a) and pending()
                    out["backing_unchanged"]=flash.read_bytes()==image
                    q.call("quit")
            except Exception as e:out["harness_error"]=type(e).__name__
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    print(json.dumps(out,indent=2))
    assert out and all(v is True for v in out.values()),"STS synthetic hardware checks failed"
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=pathlib.Path);p.add_argument("board",type=pathlib.Path)
    a=p.parse_args();run(a.qemu,a.board)
