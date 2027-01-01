#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Aggregate only public CC6/IC22 category counters around NOR lifecycle.
No raw register values, addresses, timestamps, PC, or guest data are returned.
"""
from pathlib import Path
import runpy

NAMES=("cc6_read","ccm1_read","pisel_read","cc6_write",
       "mode_disabled_write","mode_capture_write","mode_other_write","pisel_write",
       "ic22_read","ic22_enabled_write","ic22_disabled_write",
       "irq22_signal","irq22_ack","irq22_pec")
def summarize(rows,nor,cutoff):
    if cutoff is None:return {"available":False}
    starts=[];spans=[];ambiguous=0
    for ns,event,failed in nor:
        if ns>cutoff:continue
        if event=="submit" and not failed:starts.append(ns)
        elif event=="complete":
            if len(starts)!=1:
                ambiguous+=1;starts.clear()
            else:
                start=starts.pop()
                if ns>=start and not failed:spans.append((start,ns))
                else:ambiguous+=1
    counts={name:0 for name in NAMES}
    markers=dict(counts);during=dict(counts);after=dict(counts)
    for ns,cat,count in rows:
        if ns>cutoff:continue
        assert 0<=cat<len(NAMES)
        k=NAMES[cat]
        counts[k]=max(counts[k],count)
        markers[k]+=1
        if any(a<=ns<=b for a,b in spans):during[k]+=1
        elif any(0<ns-b<=100_000 for _,b in spans):after[k]+=1
    return {"available":True,"lower_bounds":counts,"sampled_markers":markers,
            "completed_unambiguous_nor_intervals":len(spans),
            "ambiguous_or_failed_intervals":ambiguous,"open_intervals":len(starts),
            "sampled_markers_during_nor":during,
            "sampled_markers_within_100us_after_nor":after,
            "sampling_is_not_exact":True,"pin_mapping_confirmed":False}

def selftest():
    n=[(10,"submit",0),(20,"complete",0),(30,"submit",0),(40,"complete",0)]
    s=summarize([(5,5,1),(15,0,1),(22,0,2),(32,8,1),(50,9,1)],n,25)
    assert s["available"] and s["completed_unambiguous_nor_intervals"]==1
    assert s["lower_bounds"]["cc6_read"]==2 and s["lower_bounds"]["mode_capture_write"]==1
    assert s["sampled_markers_during_nor"]["cc6_read"]==1
    assert s["sampled_markers_within_100us_after_nor"]["cc6_read"]==1
    assert s["lower_bounds"]["ic22_read"]==s["lower_bounds"]["ic22_enabled_write"]==0
    assert summarize([],[],None)=={"available":False}

def main():
    selftest()
    here=Path(__file__).resolve().parent
    runpy.run_path(str(here/"prepare_c55_sts_observe.py"),run_name="__main__")
    p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
    def once(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a))
        s=s.replace(a,b,1)
    once("board_events=[];sts_lifecycle=[];","board_events=[];sts_lifecycle=[];cc6_samples=[];")
    a="                            if nor_evt:"
    once(a,r'''                            cc6=re.fullmatch(r"egold-cc6-observe ns=(-?\d+) category=(\d+) count=(\d+)\s*",line)
                            if cc6:cc6_samples.append(tuple(map(int,cc6.groups())))
'''+a)
    a='                report["native_c55_board_access"]='
    once(a, '                from prepare_c55_cc6_observe import summarize as summarize_cc6\n'
            '                report["native_c55_cc6_observation"]=summarize_cc6(cc6_samples,sts_lifecycle,origin+first_error if origin is not None and first_error is not None else None)\n'+a)
    a='        "native_c55_sts_observation":report.get("native_c55_sts_observation",{}),'
    once(a,a+'\n        "native_c55_cc6_observation":report.get("native_c55_cc6_observation",{}),')
    compile(s,p.name,"exec")
    p.write_text(s,encoding="utf-8")
    print("Synthetic CC6/IC22 correlation checks passed")
if __name__=="__main__":main()
