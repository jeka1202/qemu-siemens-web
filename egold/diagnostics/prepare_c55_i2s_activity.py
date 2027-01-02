#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe I2S categories only; no payloads, addresses or execution changes."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_combined_profile.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("profile_public_order=[];","profile_public_order=[];i2s_samples=[];")
a="                            # Only shared public hardware marker families;"
once(a,r'''                            i2s=re.search(r"egold-dsp-i2s-activity ns=(-?\d+) event=([0-6]) count=(\d+)",line)
                            if i2s:i2s_samples.append(tuple(map(int,i2s.groups())))
'''+a)
a='                all_dsp_xbiu_iram=summarize_dsp_xbiu_iram(None)'
once(a,r'''                def summarize_i2s(cutoff):
                    counts={}
                    for stamp,event,count in i2s_samples:
                        if cutoff is None or stamp<=cutoff:
                            counts[str(event)]=max(counts.get(str(event),0),count)
                    return counts
                report["native_dsp_i2s_activity"]={
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_lower_bounds":summarize_i2s(observed_error_cutoff) if observed_error_cutoff is not None else {},
                    "all_lower_bounds":summarize_i2s(None)}
'''+a)
a='        "native_profile_public_order":report.get("native_profile_public_order",{}),'
once(a,a+'\n        "native_dsp_i2s_activity":report.get("native_dsp_i2s_activity",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("I2S activity observer prepared")
