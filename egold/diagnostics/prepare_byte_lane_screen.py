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
     "dsp_public_service=[];capcom_stopped=[];lane_conditions=[];lane_bit_conditions=[];lane_control=[];lane_detail=[];lane_capacity=[];lane_shadow_capacity=[];lane_candidates=[];lane_candidate_cap=[];lane_shapes=[];lane_origins=[];lane_odd_stores=[];lane_odd_reads=[]")
a="                            if cps:capcom_stopped.append(tuple(map(int,cps.groups())))"
once(a,a+r'''
                            lod=re.fullmatch(r"egold-lane-odd-store ns=(-?\d+) kind=([01]) count=(\d+)\s*",line)
                            if lod and len(lane_odd_stores)<64:lane_odd_stores.append(tuple(map(int,lod.groups())))
                            lrd=re.fullmatch(r"egold-lane-odd-read ns=(-?\d+) kind=([0-3]) count=(\d+)\s*",line)
                            if lrd and len(lane_odd_reads)<128:lane_odd_reads.append(tuple(map(int,lrd.groups())))
                            lane=re.fullmatch(r"egold-lane-cond ns=(-?\d+) classes=(\d+) count=(\d+)\s*",line)
                            if lane:
                                row=tuple(map(int,lane.groups()))
                                if row[1]<256:lane_conditions.append(row)
                            lane_bit=re.fullmatch(r"egold-lane-bit-cond ns=(-?\d+) classes=(\d+) count=(\d+)\s*",line)
                            if lane_bit:
                                row=tuple(map(int,lane_bit.groups()))
                                if row[1]<256:lane_bit_conditions.append(row)
                            ctl=re.fullmatch(r"egold-lane-control ns=(-?\d+) event=(\d+) forward=(\d+) forward_classes=(\d+) calls=(\d+) call_classes=(\d+) overflow=(\d+)\s*",line)
                            if ctl:
                                row=tuple(map(int,ctl.groups()))
                                if len(lane_control)<16 and 1<=row[1]<=16 and row[3]<256 and row[5]<256:
                                    lane_control.append(row)
                            lcdetail=re.fullmatch(r"egold-lane-control-detail ns=(-?\d+) event=(\d+) relation=([0-2]) kind=([0-1]) classes=(\d+) count=(\d+)\s*",line)
                            if lcdetail:
                                row=tuple(map(int,lcdetail.groups()))
                                if len(lane_detail)<24576 and 1<=row[1]<=16 and row[4]<256:
                                    lane_detail.append(row)
                            lccap=re.fullmatch(r"egold-lane-control-capacity ns=(-?\d+) event=(\d+) high_water=(\d+) dropped=(\d+)\s*",line)
                            if lccap:
                                row=tuple(map(int,lccap.groups()))
                                if len(lane_capacity)<16 and 1<=row[1]<=16 and row[2]<=1024:
                                    lane_capacity.append(row)
                            lsh=re.fullmatch(r"egold-lane-shadow-capacity ns=(-?\d+) event=(\d+) high_water=(\d+) dropped=(\d+)\s*",line)
                            if lsh:
                                row=tuple(map(int,lsh.groups()))
                                if len(lane_shadow_capacity)<16 and 1<=row[1]<=16 and row[2]<=4194304:
                                    lane_shadow_capacity.append(row)
                            lcan=re.fullmatch(r"egold-lane-candidate ns=(-?\d+) event=(\d+) rank=(\d+) kind=([0-1]) classes=(\d+) flags=(\d+) forms=(\d+) left=(\d+) right=(\d+)\s*",line)
                            if lcan:
                                row=tuple(map(int,lcan.groups()))
                                if len(lane_candidates)<1024 and 1<=row[1]<=16 and row[2]<=16 and row[4]<256 and row[5]<32 and all(x<256 for x in row[6:]):
                                    lane_candidates.append(row)
                            lcancap=re.fullmatch(r"egold-lane-candidate-capacity ns=(-?\d+) event=(\d+) emitted=(\d+) capped=([0-1])\s*",line)
                            if lcancap:
                                row=tuple(map(int,lcancap.groups()))
                                if len(lane_candidate_cap)<16 and 1<=row[1]<=16 and row[2]<=64:
                                    lane_candidate_cap.append(row)
                            lshape=re.fullmatch(r"egold-lane-candidate-shape ns=(-?\d+) event=(\d+) rank=(\d+) kind=([0-1]) classes=(\d+) flags=(\d+) forms=(\d+) left_kind=(\d+) right_kind=(\d+) age=(\d+) span=(\d+)\s*",line)
                            if lshape:
                                row=tuple(map(int,lshape.groups()))
                                if len(lane_shapes)<1024 and 1<=row[1]<=16 and row[2]<=16 and row[4]<256 and row[5]<32 and row[6]<256 and row[7]<32 and row[8]<32 and row[9]<6 and row[10]<6:
                                    lane_shapes.append(row)
                            lorig=re.fullmatch(r"egold-lane-candidate-origin ns=(-?\d+) event=(\d+) rank=(\d+) kind=([0-1]) classes=(\d+) left_origin=(\d+) right_origin=(\d+)\s*",line)
                            if lorig:
                                row=tuple(map(int,lorig.groups()))
                                if len(lane_origins)<1024 and 1<=row[1]<=16 and row[2]<=16 and all(x<256 for x in row[4:]):
                                    lane_origins.append(row)
''')
a='                report["native_literal_ram_scan"]='
once(a,'''                def lane_sources(mask):
                    names=("NOR","RAM_untracked","MMIO","IDCHIP","marked_DSP","unknown","byte_path","NOR_nonarray_mode_at_observation")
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
                def odd_store_summary(rows):
                    return {"samples":len(rows),
                        "external_high_byte_only_lower_bound":max((r[2] for r in rows if r[1]==0),default=0),
                        "internal_or_xbus_aligned_word_lower_bound":max((r[2] for r in rows if r[1]==1),default=0)}
                def odd_read_summary(rows):
                    names=("indirect_zero_extend_low","direct_internal_aligned","direct_xbus_high_zero_low","direct_external_high_unknown_code_low")
                    return {"samples":len(rows),"lower_bounds":{names[k]:max((r[2] for r in rows if r[1]==k),default=0) for k in range(4)}}
                def detail_summary(rows,events):
                    by={}
                    for _,event,rel,kind,tag,count in rows:
                        by.setdefault(event,[]).append((rel,kind,tag,count))
                    patterns={}
                    for row in events:
                        key=tuple(sorted(by.get(row[1],[])))
                        patterns[key]=patterns.get(key,0)+1
                    relation=("same_frame","immediate_ancestor","outer_ancestor")
                    kinds=("forward_interval","conditional_call")
                    return [{"samples":n,"groups":[{"frame_relation":relation[r],
                        "kind":kinds[k],"classes":lane_sources(tag),"count":count}
                        for r,k,tag,count in key]} for key,n in patterns.items()]
                def candidate_summary(rows,cap):
                    by={}
                    for _,event,rank,kind,tag,flags,forms,left,right in rows:
                        key=(rank,kind,tag,flags,forms,left,right)
                        slot=by.setdefault(event,{})
                        slot[key]=slot.get(key,0)+1
                    patterns={}
                    for row in cap:
                        key=tuple(sorted(by.get(row[1],{}).items()))
                        patterns[key]=patterns.get(key,0)+1
                    form_names=("move","compare","arithmetic","logic","bit","constant","unknown","source_test")
                    flag_names=("N","Z","V","C","E")
                    def names(mask,labels):
                        return [label for index,label in enumerate(labels) if mask&(1<<index)]
                    return [{"samples":n,"gates":[{"shadow_rank_capped16":rank,
                        "kind":("forward_interval","conditional_call")[kind],
                        "classes":lane_sources(tag),"flag_groups":names(flags,flag_names),
                        "producer_forms":names(forms,form_names),
                        "left_classes":lane_sources(left),"right_classes":lane_sources(right),"count":count}
                        for (rank,kind,tag,flags,forms,left,right),count in key]}
                        for key,n in patterns.items()]
                def shape_summary(rows,cap):
                    by={}
                    for _,event,rank,kind,tag,flags,forms,left,right,age,span in rows:
                        key=(rank,kind,tag,flags,forms,left,right,age,span)
                        slot=by.setdefault(event,{})
                        slot[key]=slot.get(key,0)+1
                    patterns={}
                    for row in cap:
                        key=tuple(sorted(by.get(row[1],{}).items()))
                        patterns[key]=patterns.get(key,0)+1
                    transports=("immediate","GPR","memory","derived","unknown")
                    ages=("up_to_8","9_to_64","65_to_512","513_to_4096","4097_to_32768","over_32768")
                    spans=("call","up_to_8","9_to_32","33_to_128","129_to_512","over_512")
                    forms=("move","compare","arithmetic","logic","bit","constant","unknown","source_test")
                    def names(mask,labels):
                        return [label for index,label in enumerate(labels) if mask&(1<<index)]
                    return [{"samples":n,"gates":[{"shadow_rank_capped16":rank,
                        "kind":("forward_interval","conditional_call")[kind],
                        "classes":lane_sources(tag),"producer_forms":names(form,forms),
                        "left_operand_transport":names(lk,transports),"right_operand_transport":names(rk,transports),
                        "age_instruction_bin":ages[age],"interval_byte_span_bin":spans[span],"count":count}
                        for (rank,kind,tag,flags,form,lk,rk,age,span),count in key]}
                        for key,n in patterns.items()]
                def origin_summary(rows,cap):
                    by={}
                    for _,event,rank,kind,tag,lm,rm in rows:
                        key=(rank,kind,tag,lm,rm)
                        slot=by.setdefault(event,{})
                        slot[key]=slot.get(key,0)+1
                    patterns={}
                    for row in cap:
                        key=tuple(sorted(by.get(row[1],{}).items()))
                        patterns[key]=patterns.get(key,0)+1
                    labels=("fixed_public_literal","same_4KiB_page","same_64KiB_segment","other_ordinary_array","unclassified_NOR","RAM_transit","ALU_transit",
                        "ordinary_ffs_geometry" if os.environ.get("EGOLD_LANE_FFS_RANGES") else
                        "translated_constant" if os.environ.get("EGOLD_LANE_CONSTANT_ORIGINS")=="1" else "runtime_array_touch")
                    if os.environ.get("EGOLD_LANE_RAM_WRITERS")=="1" and os.environ.get("EGOLD_LANE_CONSTANT_ORIGINS")=="1" and os.environ.get("EGOLD_LANE_RUNTIME_TOUCH")!="1" and not os.environ.get("EGOLD_LANE_FFS_RANGES"):
                        labels=("tracked_CPU_RAM_store","tracked_PEC_RAM_store","DSP_marked_source","reserved_writer_bit3","reserved_writer_bit4")+labels[5:]
                    def kinds(mask):
                        return [label for i,label in enumerate(labels) if mask&(1<<i)]
                    return [{"samples":n,"gates":[{"shadow_rank_capped16":rank,
                        "kind":("forward_interval","conditional_call")[kind],
                        "classes":lane_sources(tag),"left_origin_classes":kinds(lm),
                        "right_origin_classes":kinds(rm),"count":count}
                        for (rank,kind,tag,lm,rm),count in key]} for key,n in patterns.items()]
                def cap_summary(rows):
                    return {"samples":len(rows),"max_live_regions":max((row[2] for row in rows),default=0),
                        "dropped_regions":max((row[3] for row in rows),default=0)}
                report["native_byte_lane"]={
                    "enabled":os.environ.get("EGOLD_BYTE_TAINT")=="1",
                    "flag_condition_classes_before_error":lane_phase(lane_before(lane_conditions)),
                    "bit_condition_classes_before_error":lane_phase(lane_before(lane_bit_conditions)),
                    "flag_condition_classes_all":lane_phase(lane_conditions),
                    "bit_condition_classes_all":lane_phase(lane_bit_conditions)}
                report["native_lane_control"]={
                    "enabled":os.environ.get("EGOLD_LANE_CONTROL")=="1",
                    "odd_store_footprints_before_error":odd_store_summary(lane_before(lane_odd_stores)),
                    "odd_store_footprints_all":odd_store_summary(lane_odd_stores),
                    "odd_read_footprints_before_error":odd_read_summary(lane_before(lane_odd_reads)),
                    "odd_read_footprints_all":odd_read_summary(lane_odd_reads),
                    "literal_read_regions_before_error":lane_control_summary(lane_before(lane_control)),
                    "literal_read_regions_all":lane_control_summary(lane_control),
                    "detail_patterns_before_error":detail_summary(lane_before(lane_detail),lane_before(lane_control)),
                    "capacity_before_error":cap_summary(lane_before(lane_capacity)),
                    "shadow_capacity_before_error":{"samples":len(lane_before(lane_shadow_capacity)),
                        "max_tracked_bytes":max((row[2] for row in lane_before(lane_shadow_capacity)),default=0),
                        "dropped_write_labels":max((row[3] for row in lane_before(lane_shadow_capacity)),default=0)},
                    "candidate_detail_enabled":bool(lane_candidate_cap),
                    "candidate_patterns_before_error":candidate_summary(lane_before(lane_candidates),lane_before(lane_candidate_cap)),
                    "candidate_output_capped":any(row[3] for row in lane_before(lane_candidate_cap)),
                    "candidate_shape_enabled":bool(lane_shapes),
                    "candidate_shape_patterns_before_error":shape_summary(lane_before(lane_shapes),lane_before(lane_candidate_cap)),
                    "candidate_origin_enabled":bool(lane_origins),
                    "runtime_touch_enabled":os.environ.get("EGOLD_LANE_RUNTIME_TOUCH")=="1",
                    "ordinary_ffs_geometry_enabled":bool(os.environ.get("EGOLD_LANE_FFS_RANGES")),
                    "constant_origins_enabled":os.environ.get("EGOLD_LANE_CONSTANT_ORIGINS")=="1" and os.environ.get("EGOLD_LANE_RUNTIME_TOUCH")!="1" and not os.environ.get("EGOLD_LANE_FFS_RANGES"),
                    "ram_writer_origins_enabled":os.environ.get("EGOLD_LANE_RAM_WRITERS")=="1" and os.environ.get("EGOLD_LANE_CONSTANT_ORIGINS")=="1" and os.environ.get("EGOLD_LANE_RUNTIME_TOUCH")!="1" and not os.environ.get("EGOLD_LANE_FFS_RANGES"),
                    "candidate_origin_patterns_before_error":origin_summary(lane_before(lane_origins),lane_before(lane_candidate_cap))}
'''+a)
a='"native_capcom_stopped":report.get("native_capcom_stopped",{}),'
once(a,a+'\n        "native_byte_lane":report.get("native_byte_lane",{}),\n        "native_lane_control":report.get("native_lane_control",{}),')
compile(s,p.name,"exec")
p.write_text(s,encoding="utf-8")
