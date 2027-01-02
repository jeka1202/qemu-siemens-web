#!/usr/bin/env python3
"""Emit only approved public aggregate categories from private A/B/C reports."""
import json,sys
from pathlib import Path
def read(p):
    rows=json.loads(Path(p).read_text(encoding="utf-8-sig"))
    assert isinstance(rows,list) and len(rows)==1
    return rows[0]
def numeric(d,keys):
    d=d or {}
    return {k:d[k] for k in keys if isinstance(d.get(k),(int,bool))}
def cmp_summary(s):
    lane=s.get("native_lane_control",{})
    total=0;matching=0
    for pattern in lane.get("candidate_shape_patterns_before_error",[]):
        weight=int(pattern.get("samples",0))
        for g in pattern.get("gates",[]):
            if "compare" not in g.get("producer_forms",[]):continue
            n=weight*int(g.get("count",0));total+=n
            if ("NOR" in g.get("classes",[]) and "GPR" in g.get("left_operand_transport",[])
               and "immediate" in g.get("right_operand_transport",[])):matching+=n
    return {"compare_category_samples":total,"nor_gpr_immediate_compare_category_samples":matching,
            "source_shape_available":bool(lane.get("candidate_shape_enabled")),
            "candidate_output_capped":bool(lane.get("candidate_output_capped")),
            "capacity":numeric(lane.get("shadow_capacity_before_error",{}),
                                ("samples","max_tracked_bytes","dropped_write_labels"))}
def summary(s):
    dsp=s.get("native_dsp_model",{})
    board=s.get("native_c55_board_access",{})
    order=s.get("native_profile_public_order",{})
    return {
        "wrong_software":bool(s.get("known_error_frame_seen")),
        "accepted_lcd_bytes":s.get("native_display_accepted_bytes",0),
        "natural_exit":bool(s.get("process_exited")),
        "clean_exit":s.get("exit_code")==0,
        "dsp":numeric(dsp,("startups","halted","first_error_sample_ns")),
        "dsp_before_error":numeric(dsp.get("last_before_error_sample",{}),
            ("calls","executed","pram","pram_writes","shared_writes","host_pulses","irq_entries","enabled_groups")),
        "nor":s.get("native_c55_sts_observation",{}),
        "irq22":s.get("native_c55_cc6_observation",{}),
        "sts":s.get("native_sts_signal",{}),
        "public_board_mmio_counts":board.get("before_first_error_sample_lower_bounds",{}),
        "cmp":cmp_summary(s),
        "public_order":{"available":bool(order.get("cutoff_available")),
                        "count":len(order.get("before_error",[])),
                        "dropped":order.get("dropped",0)}
    }
def difference(a,b):
    x=a.get("native_profile_public_order",{});y=b.get("native_profile_public_order",{})
    if not(x.get("cutoff_available") and y.get("cutoff_available")):
        return {"available":False,"reason":"known error cutoff absent"}
    x=x.get("before_error",[]);y=y.get("before_error",[])
    n=0
    while n<min(len(x),len(y)) and x[n]==y[n]:n+=1
    return {"available":True,"matching_sampled_prefix":n,
            "first_distinct_sampled_marker_a":x[n] if n<len(x) else None,
            "first_distinct_sampled_marker_b":y[n] if n<len(y) else None,
            "same_sampled_order":n==len(x)==len(y),
            "note":"Marker sequence only; not first instruction divergence."}
a,b,c=[read(p) for p in sys.argv[1:4]]
for name,row in zip("ABC",(a,b,c)):
    print("Combined-Profile="+name+" "+json.dumps(summary(row),sort_keys=True,separators=(",",":")))
for name,x,y in (("A-B",a,b),("B-C",b,c)):
    print("Combined-Marker-Difference="+name+" "+json.dumps(difference(x,y),sort_keys=True,separators=(",",":")))
