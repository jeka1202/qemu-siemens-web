#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Public category-only module divider observation for the approved C55 runner."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_measured_module_clock.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("module_rate_samples=[];","module_rate_samples=[];cgu_module_samples=[];")
a='                            if nor_evt:'
once(a,r'''                            cgu_module=re.fullmatch(r"egold-cgu-module-clock ns=(-?\d+) div2=([01]) hz=(\d+) measured=([01]) count=(\d+)",line.strip())
                            if cgu_module:
                                cgu_module_samples.append(tuple(map(int,cgu_module.groups())))
'''+a)
a='                all_module_rates=summarize_module_rate(None)'
once(a,r'''                def summarize_cgu_module(cutoff):
                    classes={}
                    for ts,div2,hz,measured,count in cgu_module_samples:
                        if cutoff is not None and ts>cutoff:continue
                        key=(div2,hz,measured)
                        classes[key]=max(classes.get(key,0),count)
                    return [{"divide_by_2":bool(d),"hz":h,"measured":bool(e),"sample_lower_bound":n}
                            for (d,h,e),n in sorted(classes.items())]
                all_cgu_module=summarize_cgu_module(None)
                before_cgu_module=summarize_cgu_module(observed_error_cutoff) if observed_error_cutoff is not None else []
                report["native_cgu_measured_module_clock"]={
                    "enabled":os.environ.get("EGOLD_CGU_MEASURED_MODULE_CLK")=="1",
                    "cutoff_available":observed_error_cutoff is not None,
                    "before_error_eligible":any(r["divide_by_2"] for r in before_cgu_module),
                    "all_eligible":any(r["divide_by_2"] for r in all_cgu_module),
                    "before_error":before_cgu_module,"all":all_cgu_module}
'''+a)
a='        "native_dsp_measured_module_rate":report.get("native_dsp_measured_module_rate",{}),'
once(a,a+'\n        "native_cgu_measured_module_clock":report.get("native_cgu_measured_module_clock",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("CGU module divider observer preparation succeeded")
