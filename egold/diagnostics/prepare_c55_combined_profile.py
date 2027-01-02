#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded, public hardware-marker ordering for a combined profile.
The private report retains only category names, not raw addresses, operands,
branch outcomes, PC or guest instruction history. First sampled difference
is not a claim of first differing instruction.
"""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_c55_dsp_xbiu_iram.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("dsp_xbiu_iram_samples=[];","dsp_xbiu_iram_samples=[];profile_public_order=[];profile_order_dropped=0;profile_dsp_state=None;")
a='                            if nor_evt:'
once(a,r'''                            # Only shared public hardware marker families;
                            # sampled events are a lower bound, not a CPU trace.
                            labels=[]
                            if nor_evt:labels.append((int(nor_evt[1]),"NOR."+nor_evt[2]))
                            if cc6 and int(cc6[2]) in (11,12,13):
                                labels.append((int(cc6[1]),("IRQ22.signal","IRQ22.ack","IRQ22.pec")[int(cc6[2])-11]))
                            if dsp_gate and int(dsp_gate[2]) in (0,1,3):
                                labels.append((int(dsp_gate[1]),("DSP.clock_off","DSP.clock_on","unused","DSP.pulse_suppressed")[int(dsp_gate[2])]))
                            state=re.search(r"mask-rom-dsp: snapshot state=(active|wait|idle|fault).* ns=(-?\d+) enabled_groups=",line)
                            if state and state[1]!=profile_dsp_state:
                                profile_dsp_state=state[1]
                                labels.append((int(state[2]),"DSP."+state[1]))
                            for stamp,label in labels:
                                if len(profile_public_order)<4096:profile_public_order.append((stamp,label))
                                else:profile_order_dropped+=1
'''+a)
a='                all_dsp_xbiu_iram=summarize_dsp_xbiu_iram(None)'
once(a,r'''                report["native_profile_public_order"]={
                    "cutoff_available":observed_error_cutoff is not None,
                    "dropped":profile_order_dropped,
                    "before_error":[label for stamp,label in sorted(profile_public_order,key=lambda x:x[0])
                        if observed_error_cutoff is not None and stamp<=observed_error_cutoff]}
'''+a)
a='        "native_dsp_xbiu_iram":report.get("native_dsp_xbiu_iram",{}),'
once(a,a+'\n        "native_profile_public_order":report.get("native_profile_public_order",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
print("Combined-profile public hardware-order observer prepared")
