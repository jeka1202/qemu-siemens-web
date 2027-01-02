#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Add a bounded public DSP clock-class observation to the approved C55 runner."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_sts_cc6_candidate.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("board_events=[];sts_lifecycle=[];cc6_samples=[];sts_asserted=0;sts_released=0;sts_configured=0;",
     "board_events=[];sts_lifecycle=[];cc6_samples=[];sts_asserted=0;sts_released=0;sts_configured=0;module_rate_samples=[];")
a='                            if nor_evt:'
once(a,r'''                            module_rate=re.fullmatch(r"egold-dsp-module-rate ns=(-?\d+) mode=([0-3]) div1=([01]) hz=(\d+) measured=([01]) count=(\d+)",line.strip())
                            if module_rate:
                                module_rate_samples.append(tuple(map(int,module_rate.groups())))
'''+a)
a='                observed_error_cutoff=origin+first_error if origin is not None and first_error is not None else None'
once(a,a+r'''
                def summarize_module_rate(cutoff):
                    # The observer emits only power-of-two count samples.
                    # Classifications and lower bounds are public clock metadata.
                    classes={}
                    for ts,mode,div1,hz,measured,count in module_rate_samples:
                        if cutoff is not None and ts>cutoff:continue
                        key=(mode,div1,hz,measured)
                        classes[key]=max(classes.get(key,0),count)
                    return [{"mode":m,"divide_by_1":bool(d),"hz":h,"measured":bool(e),
                             "sample_lower_bound":n} for (m,d,h,e),n in sorted(classes.items())]
                all_module_rates=summarize_module_rate(None)
                before_module_rates=summarize_module_rate(observed_error_cutoff) if observed_error_cutoff is not None else []
                report["native_dsp_measured_module_rate"]={
                    "enabled":os.environ.get("EGOLD_DSP_PLL_MEASURED_MODULES")=="1",
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_eligible":any(r["mode"]>=2 and not r["divide_by_1"] for r in before_module_rates),
                    "all_eligible":any(r["mode"]>=2 and not r["divide_by_1"] for r in all_module_rates),
                    "before_error":before_module_rates,"all":all_module_rates}
''')
a='        "native_sts_signal":report.get("native_sts_signal",{}),'
once(a,a+'\n        "native_dsp_measured_module_rate":report.get("native_dsp_measured_module_rate",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("DSP module clock observer preparation succeeded")
