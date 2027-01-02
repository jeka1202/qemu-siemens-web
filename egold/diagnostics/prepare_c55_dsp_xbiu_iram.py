#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Public measured XBIU internal RAM request categories, no guest operands."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_dsp_acs_disable.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("dsp_acs_samples=[];","dsp_acs_samples=[];dsp_xbiu_iram_samples=[];")
a='                            if nor_evt:'
once(a,r'''                            xbiu_iram=re.fullmatch(r"egold-dsp-xbiu-iram ns=(-?\d+) event=([0-4]) measured=([01]) count=(\d+)",line.strip())
                            if xbiu_iram:
                                dsp_xbiu_iram_samples.append(tuple(map(int,xbiu_iram.groups())))
'''+a)
a='                all_dsp_acs=summarize_dsp_acs(None)'
once(a,r'''                def summarize_dsp_xbiu_iram(cutoff):
                    classes={}
                    for ts,event,measured,count in dsp_xbiu_iram_samples:
                        if cutoff is not None and ts>cutoff:continue
                        key=(event,measured)
                        classes[key]=max(classes.get(key,0),count)
                    return [{"event":e,"measured":bool(m),"sample_lower_bound":n}
                            for (e,m),n in sorted(classes.items())]
                all_dsp_xbiu_iram=summarize_dsp_xbiu_iram(None)
                before_dsp_xbiu_iram=summarize_dsp_xbiu_iram(observed_error_cutoff) if observed_error_cutoff is not None else []
                report["native_dsp_xbiu_iram"]={
                    "enabled":os.environ.get("EGOLD_DSP_MEASURED_XBIU_IRAM")=="1",
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_eligible":{0,1}<={r["event"] for r in before_dsp_xbiu_iram},
                    "before_error":before_dsp_xbiu_iram,"all":all_dsp_xbiu_iram}
'''+a)
a='        "native_dsp_acs_disable":report.get("native_dsp_acs_disable",{}),'
once(a,a+'\n        "native_dsp_xbiu_iram":report.get("native_dsp_xbiu_iram",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("XBIU IRAM observer preparation succeeded")
