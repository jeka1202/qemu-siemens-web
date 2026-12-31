#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Add only bounded byte-lane/control provenance aggregates to existing screen report."""
from pathlib import Path
import runpy
here=Path(__file__).resolve().parent
runpy.run_path(str(here/"prepare_measured_dsp_screen.py"),run_name="__main__")
p=here/"measured_dsp_screen.py";s=p.read_text(encoding="utf-8")
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
once("dsp_public_service=[];capcom_stopped=[]",
     "dsp_public_service=[];capcom_stopped=[];lane_conditions=[];lane_bit_conditions=[];lane_control=[]")
a="                            if cps:capcom_stopped.append(tuple(map(int,cps.groups())))"
once(a,a+r'''
                            lane=re.fullmatch(r"egold-lane-cond ns=(-?\d+) classes=(\d+) count=(\d+)\s*",line)
                            if lane:
                                row=tuple(map(int,lane.groups()))
                                if row[1]<128:lane_conditions.append(row)
                            lane_bit=re.fullmatch(r"egold-lane-bit-cond ns=(-?\d+) classes=(\d+) count=(\d+)\s*",line)
                            if lane_bit:
                                row=tuple(map(int,lane_bit.groups()))
                                if row[1]<128:lane_bit_conditions.append(row)
                            ctl=re.fullmatch(r"egold-lane-control ns=(-?\d+) event=(\d+) forward=(\d+) forward_classes=(\d+) calls=(\d+) call_classes=(\d+) overflow=(\d+)\s*",line)
                            if ctl:
                                row=tuple(map(int,ctl.groups()))
                                if len(lane_control)<16 and 1<=row[1]<=16 and row[3]<128 and row[5]<128:
                                    lane_control.append(row)
''')
a='                report["native_literal_ram_scan"]='
once(a,'''                def lane_sources(mask):
                    names=("NOR","RAM_untracked","MMIO","IDCHIP","marked_DSP","unknown","byte_path")
                    return [name for i,name in enumerate(names) if mask&(1<<i)]
                def lane_phase(rows):
                    out={}
                    for _,tag,count in rows:
                        out[tag]=max(out.get(tag,0),count)
                    return [{"classes":lane_sources(tag),"lower_bound":n} for tag,n in sorted(out.items())]
                def lane_control_summary(rows):
                    return [{"sample":event,"forward_regions":forward,
                        "forward_classes":lane_sources(fmask),"conditional_calls":calls,
                        "call_classes":lane_sources(cmask),"overflow":overflow}
                        for _,event,forward,fmask,calls,cmask,overflow in rows]
                lane_cutoff=origin+first_error if origin is not None and first_error is not None else None
                def lane_before(rows):
                    return [row for row in rows if lane_cutoff is not None and row[0]<=lane_cutoff]
                report["native_byte_lane"]={
                    "enabled":os.environ.get("EGOLD_BYTE_TAINT")=="1",
                    "flag_condition_classes_before_error":lane_phase(lane_before(lane_conditions)),
                    "bit_condition_classes_before_error":lane_phase(lane_before(lane_bit_conditions)),
                    "flag_condition_classes_all":lane_phase(lane_conditions),
                    "bit_condition_classes_all":lane_phase(lane_bit_conditions)}
                report["native_lane_control"]={
                    "enabled":os.environ.get("EGOLD_LANE_CONTROL")=="1",
                    "literal_read_regions_before_error":lane_control_summary(lane_before(lane_control)),
                    "literal_read_regions_all":lane_control_summary(lane_control)}
'''+a)
a='"native_capcom_stopped":report.get("native_capcom_stopped",{}),'
once(a,a+'\n        "native_byte_lane":report.get("native_byte_lane",{}),\n        "native_lane_control":report.get("native_lane_control",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
