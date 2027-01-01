#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional STS hardware candidate for the exact approved C55 profile.
All reports remain category-only. The alternate CC6B mux is a hypothesis,
not a proven physical PMB7850 register map.
"""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_cc6_observe.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
a='        cfg.write_text(config+"""'
once(a,r'''        sts_candidate=os.environ.get("EGOLD_C55_STS_CC6_CANDIDATE")=="1"
        if sts_candidate:
            if not (screen_acceptance and native_flash and c55_sram_cs2 and
                    chip=="intel-j3" and os.environ.get("EGOLD_C55_ST_LW064D")=="1"):
                raise ValueError("STS route candidate requires approved exact C55 ST profile")
            assert config.count("[gpio.aliases]")==1 and config.count("[gpio.pull-resistors]")==1
            config=config.replace("[gpio.aliases]",'[gpio.aliases]\nCAPCOM1_CC6B_CANDIDATE = "C55_FLASH_STS"',1)
            config=config.replace("[gpio.pull-resistors]","[gpio.pull-resistors]\nC55_FLASH_STS = 1",1)
            props+=", st-sts = true"
            flash_pins+=', STS = "C55_FLASH_STS"'
        report["native_sts_cc6_candidate"]=sts_candidate
'''+a)
once("board_events=[];sts_lifecycle=[];cc6_samples=[];",
     "board_events=[];sts_lifecycle=[];cc6_samples=[];sts_asserted=0;sts_released=0;sts_configured=0;")
a='                            if nor_evt:'
once(a,r'''                            if line.strip()=="egold-sts-transition asserted":sts_asserted+=1
                            if line.strip()=="egold-sts-transition released":sts_released+=1
                            if line.strip()=="egold-sts-configured":sts_configured+=1
'''+a)
a='                report["native_c55_cc6_observation"]=summarize_cc6(cc6_samples,sts_lifecycle,origin+first_error if origin is not None and first_error is not None else None)'
once(a,r'''                observed_error_cutoff=origin+first_error if origin is not None and first_error is not None else None
                cc6_cutoff=observed_error_cutoff
                if cc6_cutoff is None:
                    times=[r[0] for r in cc6_samples]+[r[0] for r in sts_lifecycle]
                    cc6_cutoff=max(times) if times else None
                report["native_c55_cc6_observation"]=summarize_cc6(cc6_samples,sts_lifecycle,cc6_cutoff)
                report["native_c55_cc6_observation"]["boundary"]="before_first_error" if observed_error_cutoff is not None else "all_available_observation"
                report["native_sts_signal"]={"candidate_enabled":sts_candidate,"asserted_edges_all":sts_asserted,
                    "released_edges_all":sts_released,"configured_commands_all":sts_configured,
                    "exact_mux_confirmed":False}''')
a='        "native_c55_cc6_observation":report.get("native_c55_cc6_observation",{}),'
once(a,a+'\n        "native_sts_signal":report.get("native_sts_signal",{}),\n        "native_sts_cc6_candidate":report.get("native_sts_cc6_candidate",False),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("STS candidate board preparation succeeded")
