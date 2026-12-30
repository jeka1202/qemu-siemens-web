#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the existing bounded screen-observation harness use explicit original DSP ROM.
No additional guest data or raw screen images are emitted.
"""
from pathlib import Path
p=Path(__file__).with_name("other_egold_cold.py")
s=p.read_text()
a="        stderr=root/'private-stderr.log'"
assert s.count(a)==1
s=s.replace(a,'''        if os.environ.get("EGOLD_REAL_DSP_PROGRAM") and os.environ.get("EGOLD_REAL_DSP_DATA"):
            cmd+=["-global","pmb7850-mailbox.egold-oak-mask-rom=on",
                  "-global","pmb7850-mailbox.egold-oak-program="+os.environ["EGOLD_REAL_DSP_PROGRAM"],
                  "-global","pmb7850-mailbox.egold-oak-data="+os.environ["EGOLD_REAL_DSP_DATA"]]
        stderr=root/'private-stderr.log' ''',1)
a='                report["unchanged_image"]=flash.read_bytes()==original\n            elif lcd_calls'
assert s.count(a)==1
s=s.replace(a,'''                report["native_dsp_model"]={"startups":0,"halted":False}
                if debug.exists():
                    with debug.open("r",encoding="utf-8",errors="replace") as stream:
                        for line in stream:
                            if "mask-rom-dsp: startup complete" in line:report["native_dsp_model"]["startups"]+=1
                            stats=re.search(r"mask-rom-dsp: snapshot state=(active|wait|idle|fault) calls=(\\d+) instr=(\\d+) pram=(\\d+) pw=(\\d+) sw=(\\d+) pulses=(\\d+) irq=(\\d+)",line)
                            if stats:
                                report["native_dsp_model"]["latest_snapshot"]={"state":stats[1],**dict(zip(("calls","executed","pram","pram_writes","shared_writes","host_pulses","irq_entries"),map(int,stats.groups()[1:])))}
                            m=re.search(r"Mask ROM DSP halted pc=([0-9a-fA-F]{4}) result=([0-9]+)(?: op=([a-z0-9_]+) form=([a-z0-9_]+) a0=([a-zA-Z0-9_/-]+) a1=([a-zA-Z0-9_/-]+) a2=([a-zA-Z0-9_/-]+))?",line)
                            if m:report["native_dsp_model"].update({"halted":True,"dsp_pc":m[1],"program_space":"PRAM" if int(m[1],16)<0x1000 else "PROM","result":int(m[2]),"mnemonic":m[3],"form":m[4],"operand_classes":[m[5],m[6],m[7]]})
                report["unchanged_image"]=flash.read_bytes()==original
            elif lcd_calls''',1)
a='    return {"unchanged_image":report.get("unchanged_image") is True and report.get("sha256")==FW24,'
assert s.count(a)==1
s=s.replace(a,'    return {"native_dsp_model":report.get("native_dsp_model",{}),\n        "unchanged_image":report.get("unchanged_image") is True and report.get("sha256")==FW24,',1)
compile(s,"measured_dsp_screen.py","exec")
p.with_name("measured_dsp_screen.py").write_text(s,encoding="utf-8")
