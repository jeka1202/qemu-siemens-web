#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Correlate existing ordinary NOR lifecycle and keypad observer markers.

This does not select a pin mapping or change the emulated device. Input marker
counters are sampled at powers of two. Zero markers inside an interval cannot
prove no input accesses. Submit/complete are existing model lifecycle events,
not a measured physical STS waveform. Only aggregate counts are exported.
"""
from pathlib import Path
import runpy

def summarize(nor, board, cutoff):
    if cutoff is None:
        return {"available":False}
    starts=[]; spans=[]; ambiguous=0
    for ns,event,failed in nor:
        if ns>cutoff: continue
        if event=="submit" and not failed:
            starts.append(ns)
        elif event=="complete":
            if len(starts)!=1:
                ambiguous+=1
                starts.clear()
            else:
                start=starts.pop()
                if ns>=start and not failed:spans.append((start,ns))
                else:ambiguous+=1
    counts={"keypad_input":0,"keypad_output":0,"other_board_port":0}
    during=dict(counts)
    for group,ns,cat,count in board:
        if ns>cutoff:continue
        k=("keypad_input" if cat in (0,1) else "keypad_output") if group=="keypad" else "other_board_port"
        counts[k]+=1
        if any(start<=ns<=end for start,end in spans):during[k]+=1
    return {"available":True,"completed_unambiguous_intervals":len(spans),
            "ambiguous_or_failed_intervals":ambiguous,"open_intervals":len(starts),
            "sampled_markers":counts,"sampled_markers_in_completed_intervals":during,
            "sampling_is_not_exact":True,"pin_mapping_confirmed":False}

def selftest():
    n=[(10,"submit",0),(20,"complete",0),(30,"submit",0),(40,"complete",0)]
    b=[("keypad",9,0,1),("keypad",15,1,1),("keypad",25,2,1),("port",35,1,1)]
    s=summarize(n,b,25)
    assert s["completed_unambiguous_intervals"]==1 and s["open_intervals"]==0
    assert s["sampled_markers"]["keypad_input"]==2
    assert s["sampled_markers_in_completed_intervals"]=={"keypad_input":1,"keypad_output":0,"other_board_port":0}
    assert summarize(n,b,None)=={"available":False}
    assert summarize([(1,"submit",0),(2,"submit",0),(3,"complete",0)],[],5)["ambiguous_or_failed_intervals"]==1

def main():
    selftest()
    here=Path(__file__).resolve().parent
    runpy.run_path(str(here/"prepare_byte_lane_screen.py"),run_name="__main__")
    p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
    def once(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a))
        s=s.replace(a,b,1)
    once("board_events=[];rf_events=[];", "board_events=[];sts_lifecycle=[];rf_events=[];")
    a='                            if nor_evt:'
    once(a,a+'\n                                sts_lifecycle.append((int(nor_evt.group(1)),nor_evt.group(2),int(nor_evt.group(3))))')
    a='                report["native_c55_board_access"]='
    once(a, '                from prepare_c55_sts_observe import summarize as summarize_sts\n'
            '                report["native_c55_sts_observation"]=summarize_sts(sts_lifecycle,board_events,origin+first_error if origin is not None and first_error is not None else None)\n'+a)
    a='        "native_c55_board_access":report.get("native_c55_board_access",{}),'
    once(a,a+'\n        "native_c55_sts_observation":report.get("native_c55_sts_observation",{}),')
    compile(s,p.name,"exec")
    p.write_text(s,encoding="utf-8")
    print("Synthetic STS correlation checks passed")
if __name__=="__main__":
    main()
