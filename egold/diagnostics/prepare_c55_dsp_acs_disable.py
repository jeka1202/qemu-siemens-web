#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Public disabled ACS categories; no DSP operands or firmware data."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_dsp_clock_gate.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("dsp_gate_samples=[];","dsp_gate_samples=[];dsp_acs_samples=[];")
a='                            if nor_evt:'
once(a,r'''                            dsp_acs=re.fullmatch(r"egold-dsp-acs-disable ns=(-?\d+) event=([0-2]) measured=([01]) count=(\d+)",line.strip())
                            if dsp_acs:
                                dsp_acs_samples.append(tuple(map(int,dsp_acs.groups())))
'''+a)
a='                all_dsp_gate=summarize_dsp_gate(None)'
once(a,r'''                def summarize_dsp_acs(cutoff):
                    classes={}
                    for ts,event,measured,count in dsp_acs_samples:
                        if cutoff is not None and ts>cutoff:continue
                        key=(event,measured)
                        classes[key]=max(classes.get(key,0),count)
                    return [{"event":e,"measured":bool(m),"sample_lower_bound":n}
                            for (e,m),n in sorted(classes.items())]
                all_dsp_acs=summarize_dsp_acs(None)
                before_dsp_acs=summarize_dsp_acs(observed_error_cutoff) if observed_error_cutoff is not None else []
                report["native_dsp_acs_disable"]={
                    "enabled":os.environ.get("EGOLD_DSP_MEASURED_ACS_DISABLE")=="1",
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_eligible":bool(before_dsp_acs),
                    "before_error":before_dsp_acs,"all":all_dsp_acs}
'''+a)
a='        "native_dsp_clock_gate":report.get("native_dsp_clock_gate",{}),'
once(a,a+'\n        "native_dsp_acs_disable":report.get("native_dsp_acs_disable",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("Disabled ACS observer preparation succeeded")
