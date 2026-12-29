#!/usr/bin/env python3
"""Compatibility audit of current hardware patches against newer upstream.
Runs only on a scratch CI checkout, never changes user working tree or main.
No rebuild or firmware use; successful local patches committed to temporary
checkout, failed patches rolled back before continuing. No network push.
"""
import argparse,json,pathlib,subprocess,sys,shutil

ROOT=pathlib.Path(__file__).resolve().parents[2]
SKIP={
    "SCU EXI":"latest upstream has full SCU external interrupts/protection",
    "GPT phase":"latest upstream has prescaler model ea879880",
    "PEC EOP":"latest upstream has cb3ab121",
    "CPU pointer/locked IRQ/odd word":"latest upstream has core/pipeline/PEC fixes; require physical regression before choosing",
    "SCXT erratum":"latest core changed; require fresh regression rather than duplicate patch",
}
def audit(src,cross):
    board=cross/"siemens-c60.toml"
    commands=[
      ("W30",["egold/nor/apply_w30.py","--qemu",str(src)]),
      ("J3A",["egold/nor/apply_j3.py",str(src)]),
      ("J3A read command",["egold/nor/apply_j3_read_command.py",str(src)]),
      ("Linear bus",["egold/boot/apply_linear_bus.py",str(src)]),
      ("CC7 data",["egold/hardware/apply_cc7.py",str(src)]),
      ("PMB SRAM",["egold/sram/apply_pmb7850_sram.py",str(src)]),
      ("Core IRAM",["egold/iram/apply_core_iram.py",str(src)]),
      ("AMD flash",["egold/amd/apply_lv128ml.py",str(src)]),
      ("SecSi routing",["egold/secsi/apply_secsi_read_alias.py",str(src)]),
      ("TPU",["egold/tpu/apply_tpu.py",str(src)]),
      ("Board inputs",["egold/boardid/apply_c60_boardid.py",str(src),str(board)]),
      ("XBUS IDs",["egold/xbusid/apply_startup_ids.py",str(src)]),
      ("RTC",["egold/rtc/apply_rtc.py",str(src)]),
      ("Mailbox",["egold/mailbox/apply_mailbox.py",str(src)]),
      ("TWI GPIO",["egold/twi/apply_twi.py",str(src)]),
      ("Keypad",["egold/keypad/apply_keypad.py",str(src)]),
      ("CAPCOM",["egold/capcom/apply_capcom.py",str(src)]),
      ("SSC/Epson LCD",["egold/lcd/apply_lcd.py",str(src),str(board)]),
      ("PCF8812",["egold/lcd/apply_pcf8812.py",str(src),str(board)]),
      ("CPU observation",["egold/diagnostics/apply_cpu_status.py",str(src)]),
      ("PCL",["egold/hardware/apply_pcl.py",str(src)]),
    ]
    def git(*args,check=True):
        return subprocess.run(["git","-C",str(src),*args],check=check,capture_output=True,text=True)
    if git("status","--porcelain").stdout.strip():raise RuntimeError("Audit expects freshly cloned checkout")
    results=[]
    for name,argv in commands:
        files={p.name:p.read_bytes() for p in cross.glob("*.toml")}
        proc=subprocess.run([sys.executable,str(ROOT/argv[0]),*argv[1:]],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=90)
        if proc.returncode==0:
            git("add","-A")
            git("-c","user.name=CI audit","-c","user.email=ci@example.invalid","commit","--allow-empty","-m","Scratch "+name)
            results.append({"patch":name,"applies":True})
        else:
            git("reset","--hard","HEAD");git("clean","-fd")
            for p in cross.glob("*.toml"):p.unlink()
            for k,v in files.items():(cross/k).write_bytes(v)
            # Report the exception category, not source fragments or values.
            err=proc.stderr.strip().splitlines()
            last=err[-1].split(":")[0] if err else "nonzero exit"
            results.append({"patch":name,"applies":False,"error_category":last[:80]})
    return {"upstream":"39bbb06f377ff44260f2769f627496239165f66e","applied":sum(x["applies"] for x in results),"patches":results,"deferred_for_regression":SKIP}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("scratch",type=pathlib.Path);p.add_argument("cross",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    s=json.dumps(audit(a.scratch.resolve(),a.cross.resolve()),indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
