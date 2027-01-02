#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Public DSP clock-request categories; no guest data or branch export."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_cgu_measured_clock.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("cgu_module_samples=[];","cgu_module_samples=[];dsp_gate_samples=[];")
a='                            if nor_evt:'
once(a,r'''                            dsp_gate=re.fullmatch(r"egold-dsp-clock-gate ns=(-?\d+) event=([0-3]) measured=([01]) count=(\d+)",line.strip())
                            if dsp_gate:
                                dsp_gate_samples.append(tuple(map(int,dsp_gate.groups())))
'''+a)
a='                all_cgu_module=summarize_cgu_module(None)'
once(a,r'''                def summarize_dsp_gate(cutoff):
                    classes={}
                    for ts,event,measured,count in dsp_gate_samples:
                        if cutoff is not None and ts>cutoff:continue
                        key=(event,measured)
                        classes[key]=max(classes.get(key,0),count)
                    return [{"event":e,"measured":bool(m),"sample_lower_bound":n}
                            for (e,m),n in sorted(classes.items())]
                all_dsp_gate=summarize_dsp_gate(None)
                before_dsp_gate=summarize_dsp_gate(observed_error_cutoff) if observed_error_cutoff is not None else []
                report["native_dsp_clock_gate"]={
                    "enabled":os.environ.get("EGOLD_DSP_MEASURED_CLOCK_GATE")=="1",
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_eligible":any(r["event"]==2 for r in before_dsp_gate),
                    "before_error":before_dsp_gate,"all":all_dsp_gate}
'''+a)
a='        "native_cgu_measured_module_clock":report.get("native_cgu_measured_module_clock",{}),'
once(a,a+'\n        "native_dsp_clock_gate":report.get("native_dsp_clock_gate",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("DSP clock gate observer preparation succeeded")
