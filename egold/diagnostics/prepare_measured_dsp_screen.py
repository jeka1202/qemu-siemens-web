#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Make the existing bounded screen-observation harness use explicit original DSP ROM.
No additional guest data or raw screen images are emitted.
"""
from pathlib import Path
p=Path(__file__).with_name("other_egold_cold.py")
s=p.read_text()
a='    if j3a_timing_reference:\n        if chip!="intel-j3" or not native_flash:'
assert s.count(a)==1
s=s.replace(a,'''    if os.environ.get("EGOLD_C55_ST_LW064D")=="1":
        if chip!="intel-j3" or not native_flash or j3a_timing_reference:
            raise ValueError("ST candidate requires the native independent 8MiB reference profile")
        from lcd_call_trace import FW24
        if hashlib.sha256(original).hexdigest()!=FW24:
            raise ValueError("Exact authorized public C55 reference required")
        props="vid = 0x0020, pid = 0x0017"
        report["native_flash_profile"]="st-m58lw064d-candidate"
    else:
        report["native_flash_profile"]="intel-j3a-control" if chip=="intel-j3" else chip
    if j3a_timing_reference:
        if chip!="intel-j3" or not native_flash:''',1)
a="        stderr=root/'private-stderr.log'"
assert s.count(a)==1
s=s.replace(a,'''        if os.environ.get("EGOLD_REAL_DSP_PROGRAM") and os.environ.get("EGOLD_REAL_DSP_DATA"):
            cmd+=["-global","pmb7850-tpu.egold-measured=on",
                  "-global","pmb7850-mailbox.egold-oak-mask-rom=on",
                  "-global","pmb7850-mailbox.egold-oak-program="+os.environ["EGOLD_REAL_DSP_PROGRAM"],
                  "-global","pmb7850-mailbox.egold-oak-data="+os.environ["EGOLD_REAL_DSP_DATA"]]
        if os.environ.get("EGOLD_OAK_PACED")=="1":
            cmd+=["-global","pmb7850-mailbox.egold-oak-paced=on"]
        if os.environ.get("EGOLD_NO_CARD_SIM")=="1":
            cmd+=["-global","pmb7850-sim.egold-no-card=on"]
        if os.environ.get("EGOLD_CGU_PLL52")=="1":
            cmd+=["-global","pmb7850-cgu.egold-pll-52=on"]
        if os.environ.get("EGOLD_LITERAL_TRACE")=="1":
            from lcd_call_trace import FW24
            marker=b"Wrong Software"
            if not screen_acceptance or hashlib.sha256(original).hexdigest()!=FW24 or original.count(marker)!=1:
                raise ValueError("Exact authorized public literal reference not available")
            env["EGOLD_LITERAL_OFFSET"]=str(original.index(marker))
        stderr=root/'private-stderr.log' ''',1)
a='                    hold_start=guest_clock() if virtual_key_hold else None'
assert s.count(a)==1
s=s.replace(a,a+'\n                    report["dsp_clock_origin_ns"]=hold_start',1)
a='                report["unchanged_image"]=flash.read_bytes()==original\n            elif lcd_calls'
assert s.count(a)==1
s=s.replace(a,'''                report["native_dsp_model"]={"startups":0,"halted":False}
                snapshots=[];tpu_samples=[];cgu_samples=[];sim_samples=[];nor_upper=[];nor_lock=[];division_samples=[];scu_ident_samples=[];idchip_path_samples=[];idchip_shapes=[];idchip_follow_stores=[];idchip_near_ram=[];pec_bus=[];ebu_cs2_reads=[];literal_samples=[];literal_ready=False;literal_context=[];literal_pointer=[];literal_origin=[];literal_lineage=[];literal_alu=[];literal_destination=[];literal_consumer=[];literal_second=[];literal_branches=[];literal_branch_operands=[];literal_branch_ram=[]
                if debug.exists():
                    with debug.open("r",encoding="utf-8",errors="replace") as stream:
                        for line in stream:
                            if line.strip()=="egold-public-literal-ready":literal_ready=True
                            lit=re.fullmatch(r"egold-public-literal ns=(-?\\d+) group=([0123]) count=(\\d+) coverage=(\\d+)\\s*",line)
                            if lit:literal_samples.append(tuple(map(int,lit.groups())))
                            lc=re.fullmatch(r"egold-public-literal-context ns=(-?\\d+) sites=(\\d+) depth=(\\d+) matched_returns=(\\d+) resyncs=(\\d+) pointer_frames=(\\d+) nearest=(\\d+) gap=(\\d+)\\s*",line)
                            if lc:literal_context.append(tuple(map(int,lc.groups())))
                            lp=re.fullmatch(r"egold-public-literal-pointer ns=(-?\\d+) form=(\\d+) ext=(\\d+) writer_seen=([01]) writer=(\\d+) gap=(\\d+) writer_sites=(\\d+) same_nesting=([01])\\s*",line)
                            if lp:literal_pointer.append(tuple(map(int,lp.groups())))
                            lo=re.fullmatch(r"egold-public-literal-origin ns=(-?\\d+) seen=([01]) kind=(\\d+) gap=(\\d+) increments=(\\d+) same_nesting=([01])\\s*",line)
                            if lo:literal_origin.append(tuple(map(int,lo.groups())))
                            ll=re.fullmatch(r"egold-public-literal-lineage ns=(-?\\d+) root=([01]) kind=(\\d+) gap=(\\d+) copies=(\\d+) increments=(\\d+) same_nesting=([01])\\s*",line)
                            if ll:literal_lineage.append(tuple(map(int,ll.groups())))
                            la=re.fullmatch(r"egold-public-literal-alu ns=(-?\\d+) op=(\\d+) form=(\\d+) left=(\\d+) right=(\\d+)\\s*",line)
                            if la:literal_alu.append(tuple(map(int,la.groups())))
                            ld=re.fullmatch(r"egold-public-literal-destination ns=(-?\\d+) event=(\\d+) stores=(\\d+) reads=(\\d+) other=(\\d+) written=(\\d+) consumed=(\\d+) current=(\\d+) contiguous=([01]) gap=(\\d+)\\s*",line)
                            if ld:literal_destination.append(tuple(map(int,ld.groups())))
                            lu=re.fullmatch(r"egold-public-literal-consumer ns=(-?\\d+) class=(\\d+) form=(\\d+) sites=(\\d+) relation=(\\d+)\\s*",line)
                            if lu:literal_consumer.append(tuple(map(int,lu.groups())))
                            ls=re.fullmatch(r"egold-public-literal-second ns=(-?\\d+) event=(\\d+) stores=(\\d+) reads=(\\d+) other=(\\d+) written=(\\d+) consumed=(\\d+) current=(\\d+) contiguous=([01]) gap=(\\d+) class=(\\d+) form=(\\d+) sites=(\\d+)\\s*",line)
                            if ls:literal_second.append(tuple(map(int,ls.groups())))
                            lb=re.fullmatch(r"egold-public-literal-branch ns=(-?\\d+) rank=(\\d+) found=([01]) gap=(\\d+) code=(\\d+) taken=([01]) flag_gap=(\\d+) flag_class=(\\d+) flag_mem=(\\d+) mask=(\\d+)\\s*",line)
                            if lb:literal_branches.append(tuple(map(int,lb.groups())))
                            lbo=re.fullmatch(r"egold-public-literal-branch-operands ns=(-?\\d+) rank=(\\d+) op=(\\d+) left=(\\d+) leftmem=(\\d+) right=(\\d+) rightmem=(\\d+)\\s*",line)
                            if lbo:literal_branch_operands.append(tuple(map(int,lbo.groups())))
                            lbr=re.fullmatch(r"egold-public-literal-branch-ram ns=(-?\\d+) rank=(\\d+) leftwriter=(\\d+) leftsource=(\\d+) rightwriter=(\\d+) rightsource=(\\d+)\\s*",line)
                            if lbr:literal_branch_ram.append(tuple(map(int,lbr.groups())))
                            if "mask-rom-dsp: startup complete" in line:report["native_dsp_model"]["startups"]+=1
                            stats=re.search(r"mask-rom-dsp: snapshot state=(active|wait|idle|fault) calls=(\\d+) instr=(\\d+) pram=(\\d+) pw=(\\d+) sw=(\\d+) pulses=(\\d+) irq=(\\d+) ns=(-?\\d+) enabled_groups=(\\d+)",line)
                            if stats:
                                report["native_dsp_model"]["latest_snapshot"]={"state":stats[1],**dict(zip(("calls","executed","pram","pram_writes","shared_writes","host_pulses","irq_entries","absolute_ns","enabled_groups"),map(int,stats.groups()[1:])))}
                                snapshots.append(report["native_dsp_model"]["latest_snapshot"])
                            nup=re.search(r"egold-j3-upper: ns=(-?\\d+) phase=([123])",line)
                            if nup:nor_upper.append(tuple(map(int,nup.groups())))
                            nlk=re.fullmatch(r"egold-j3-lock ns=(-?\\d+) category=([12345])\\s*",line)
                            if nlk:nor_lock.append(tuple(map(int,nlk.groups())))
                            dv=re.fullmatch(r"egold-c166-division ns=(-?\\d+) form=([1234]) category=([012]) count=(\\d+)\\s*",line)
                            if dv:division_samples.append(tuple(map(int,dv.groups())))
                            si=re.fullmatch(r"egold-scu-ident ns=(-?\\d+) kind=([012345]) count=(\\d+)\\s*",line)
                            if si:scu_ident_samples.append(tuple(map(int,si.groups())))
                            icp=re.fullmatch(r"egold-idchip-path ns=(-?\\d+) group=([012]) count=(\\d+)\\s*",line)
                            if icp:idchip_path_samples.append(tuple(map(int,icp.groups())))
                            ish=re.fullmatch(r"egold-idchip-shape ns=(-?\\d+) op=(\\d+) left=(\\d+) right=(\\d+) la=(\\d+) ra=(\\d+) gap=(\\d+)\\s*",line)
                            if ish:idchip_shapes.append(tuple(map(int,ish.groups())))
                            ifs=re.fullmatch(r"egold-idchip-follow-store ns=(-?\\d+) group=([0123]) count=(\\d+)\\s*",line)
                            if ifs:idchip_follow_stores.append(tuple(map(int,ifs.groups())))
                            inr=re.fullmatch(r"egold-idchip-near-ram ns=(-?\\d+) group=([0-9]|1[0-3]) count=(\\d+)\\s*",line)
                            if inr:idchip_near_ram.append(tuple(map(int,inr.groups())))
                            pb=re.fullmatch(r"egold-pec-bus ns=(-?\\d+) group=([0-7]) count=(\\d+)\\s*",line)
                            if pb:pec_bus.append(tuple(map(int,pb.groups())))
                            eb=re.fullmatch(r"egold-ebu-cs2-read ns=(-?\\d+) clocks=([2-9]|1[0-9]) charged=([01]) count=(\\d+)\\s*",line)
                            if eb:ebu_cs2_reads.append(tuple(map(int,eb.groups())))
                            sim=re.search(r"egold-sim: ns=(-?\\d+) group=([0123]) write=([01]) count=(\\d+)",line)
                            if sim:sim_samples.append(tuple(map(int,sim.groups())))
                            cgu=re.search(r"egold-cgu: ns=(-?\\d+) pll=([01]) dsp_pll=([01]) divider=([012]) core_hz=(\\d+)",line)
                            if cgu:cgu_samples.append(tuple(map(int,cgu.groups())))
                            tpu=re.search(r"egold-tpu: ns=(-?\\d+) group=([0123]) write=([01]) count=(\\d+)",line)
                            if tpu:tpu_samples.append(tuple(map(int,tpu.groups())))
                            m=re.search(r"Mask ROM DSP halted pc=([0-9a-fA-F]{4}) result=([0-9]+)(?: op=([a-z0-9_]+) form=([a-z0-9_]+) a0=([a-zA-Z0-9_/-]+) a1=([a-zA-Z0-9_/-]+) a2=([a-zA-Z0-9_/-]+))?",line)
                            if m:report["native_dsp_model"].update({"halted":True,"dsp_pc":m[1],"program_space":"PRAM" if int(m[1],16)<0x1000 else "PROM","result":int(m[2]),"mnemonic":m[3],"form":m[4],"operand_classes":[m[5],m[6],m[7]]})
                origin=report.get("dsp_clock_origin_ns")
                first_error=None
                from lcd_call_trace import ERROR_RGB
                for frame in report.get("early_frame_samples",[])+report.get("late_screen_samples",[]):
                    if frame.get("frame_inspection",{}).get("sha256_rgb")==ERROR_RGB and isinstance(frame.get("before_capture_ns"),int):
                        first_error=frame["before_capture_ns"];break
                literal_total={};literal_before={};literal_coverage=0;literal_before_coverage=0
                literal_keys=("no_linear_cfi_mapping","linear_cfi_value_nonmatch","linear_cfi_literal_match_io","linear_cfi_literal_match_romd")
                for ns,group,count,coverage in literal_samples:
                    if not (0<=coverage<=14):continue
                    key=literal_keys[group]
                    literal_total[key]=max(count,literal_total.get(key,0))
                    literal_coverage=max(literal_coverage,coverage)
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        literal_before[key]=max(count,literal_before.get(key,0))
                        literal_before_coverage=max(literal_before_coverage,coverage)
                report["native_literal"]={"probe_enabled":os.environ.get("EGOLD_LITERAL_TRACE")=="1","probe_ready":literal_ready,
                    "observed_counts_lower_bounds":literal_total,"before_first_error_sample_lower_bounds":literal_before,
                    "matched_unique_bytes":literal_coverage,"matched_unique_bytes_before_first_error_sample":literal_before_coverage}
                lc_before=[x for x in literal_context if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def lc_summary(rows):
                    if not rows:return {"observations":0}
                    return {"observations":len(rows),"distinct_read_sites_lower_bound":max(x[1] for x in rows),
                        "observed_call_depth_range":[min(x[2] for x in rows),max(x[2] for x in rows)],
                        "matched_returns_at_last":rows[-1][3],"chain_resyncs_at_last":rows[-1][4],
                        "pointer_candidate_frames_max":max(x[5] for x in rows),
                        "nearest_pointer_frame_distance_min":min((x[6] for x in rows if x[6]),default=0),
                        "instructions_since_immediate_call_range":[min(x[7] for x in rows),max(x[7] for x in rows)]}
                report["native_literal_context"]={"all":lc_summary(literal_context),"before_first_error_sample":lc_summary(lc_before)}
                lp_before=[x for x in literal_pointer if first_error is not None and origin is not None and x[0]<=origin+first_error]
                forms=("unknown","immediate","register_copy","direct_memory","indirect_memory","postincrement_memory","displaced_memory","memory_to_memory","alu","bit","shift","pointer_increment")
                def pointer_summary(rows):
                    if not rows:return {"observations":0}
                    first=rows[0]
                    return {"observations":len(rows),"first_read":{"form":forms[first[1]] if first[1]<len(forms) else "other",
                        "extension_mode":first[2],"tracked_writer_seen":bool(first[3]),
                        "writer_category":forms[first[4]] if first[4]<len(forms) else "other",
                        "instructions_since_writer":first[5],"same_nesting":bool(first[7])},
                        "reader_forms":sorted(set(forms[x[1]] if x[1]<len(forms) else "other" for x in rows)),
                        "tracked_writer_categories":sorted(set(forms[x[4]] if x[4]<len(forms) else "other" for x in rows if x[3])),
                        "distinct_writer_sites_lower_bound":max(x[6] for x in rows)}
                report["native_literal_pointer"]={"all":pointer_summary(literal_pointer),"before_first_error_sample":pointer_summary(lp_before)}
                lo_before=[x for x in literal_origin if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def origin_summary(rows):
                    if not rows:return {"observations":0}
                    first=rows[0]
                    return {"observations":len(rows),"first_read":{"origin_seen":bool(first[1]),
                        "origin_category":forms[first[2]] if first[2]<len(forms) else "other",
                        "instructions_since_origin":first[3],"automatic_increments_before_read":first[4],"same_nesting":bool(first[5])},
                        "origin_categories":sorted(set(forms[x[2]] if x[2]<len(forms) else "other" for x in rows if x[1])),
                        "increment_count_range":[min(x[4] for x in rows),max(x[4] for x in rows)]}
                report["native_literal_origin"]={"all":origin_summary(literal_origin),"before_first_error_sample":origin_summary(lo_before)}
                ll_before=[x for x in literal_lineage if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def lineage_summary(rows):
                    if not rows:return {"observations":0}
                    first=rows[0]
                    return {"observations":len(rows),"first_read":{"root_seen":bool(first[1]),
                        "root_category":forms[first[2]] if first[2]<len(forms) else "other",
                        "instructions_since_root":first[3],"copy_depth":first[4],"total_auto_increments":first[5],
                        "same_nesting":bool(first[6])},
                        "root_categories":sorted(set(forms[x[2]] if x[2]<len(forms) else "other" for x in rows if x[1])),
                        "copy_depth_range":[min(x[4] for x in rows),max(x[4] for x in rows)]}
                report["native_literal_lineage"]={"all":lineage_summary(literal_lineage),"before_first_error_sample":lineage_summary(ll_before)}
                la_before=[x for x in literal_alu if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def alu_summary(rows):
                    if not rows:return {"observations":0}
                    ops=("unknown","add","add_carry","subtract","subtract_carry","xor","and","or","compare")
                    rhs=("unknown","immediate","register")
                    def category(names,n):return names[n] if n<len(names) else "other"
                    combinations=sorted(set((category(ops,x[1]),category(rhs,x[2]),category(forms,x[3]),category(forms,x[4])) for x in rows))
                    return {"observations":len(rows),"combinations":[{"operation":x[0],"right_form":x[1],"left_origin":x[2],"right_origin":x[3]} for x in combinations]}
                report["native_literal_alu"]={"all":alu_summary(literal_alu),"before_first_error_sample":alu_summary(la_before)}
                ld_before=[x for x in literal_destination if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def dest_summary(rows):
                    if not rows:return {"observations":0}
                    latest=rows[-1]
                    return {"observations":len(rows),"observed_ram_stores":latest[2],"observed_ram_reads_lower_bound":latest[3],
                        "nonram_store_attempts":latest[4],"written_unique_bytes":latest[5],"consumed_unique_bytes":latest[6],
                        "ever_contiguous_full_literal":any(x[8] for x in rows),
                        "first_read_gap_instructions":next((x[9] for x in rows if x[1]==2),0)}
                report["native_literal_destination"]={"all":dest_summary(literal_destination),"before_first_error_sample":dest_summary(ld_before)}
                lu_before=[x for x in literal_consumer if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def consumer_summary(rows):
                    if not rows:return {"observations":0}
                    kinds=("unknown","move_to_register","memory_to_memory_move","alu","other")
                    relations=("no_observed_copy_call","same_copy_call","retained_copy_ancestor","copy_call_not_retained","nesting_changed")
                    def category(names,n):return names[n] if n<len(names) else "other"
                    return {"observations":len(rows),"consumer_instruction_classes":sorted(set(category(kinds,x[1]) for x in rows)),
                        "consumer_forms":sorted(set(category(forms,x[2]) for x in rows)),
                        "distinct_reader_sites_lower_bound":max(x[3] for x in rows),
                        "observed_copy_call_relations":sorted(set(category(relations,x[4]) for x in rows))}
                report["native_literal_consumer"]={"all":consumer_summary(literal_consumer),"before_first_error_sample":consumer_summary(lu_before)}
                ls_before=[x for x in literal_second if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def second_summary(rows):
                    out=dest_summary(rows)
                    reads=[x for x in rows if x[1]==2]
                    if reads:
                        kinds=("unknown","move_to_register","memory_to_memory_move","alu","other")
                        out.update(consumer_instruction_classes=sorted(set(kinds[x[10]] if x[10]<len(kinds) else "other" for x in reads)),
                            consumer_forms=sorted(set(forms[x[11]] if x[11]<len(forms) else "other" for x in reads)),
                            distinct_reader_sites_lower_bound=max(x[12] for x in reads))
                    return out
                report["native_literal_second"]={"all":second_summary(literal_second),"before_first_error_sample":second_summary(ls_before)}
                lb_before=[x for x in literal_branches if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def branch_summary(rows):
                    kinds=("unknown","move_to_register","memory_to_memory_move","alu","other")
                    memory=("none","nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    def category(names,n):return names[n] if n<len(names) else "other"
                    return {"observed_call_frames":len(rows),"ranked_predecessors":[{"frame_rank":x[1],"found":bool(x[2]),
                        "instructions_before_call":x[3],"condition_code_category":x[4],"taken":bool(x[5]),
                        "instructions_since_observed_flags":x[6],"observed_flag_writer_class":category(kinds,x[7]),
                        "same_instruction_load_category":category(memory,x[8]),"flag_update_kind":x[9]} for x in rows]}
                report["native_literal_branches"]={"all":branch_summary(literal_branches),"before_first_error_sample":branch_summary(lb_before)}
                lbo_before=[x for x in literal_branch_operands if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def branch_operand_summary(rows):
                    ops=("unknown","add","add_carry","subtract","subtract_carry","xor","and","or","compare")
                    memory=("none","nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    origins=forms+("direct_sfr",)
                    def category(names,n):return names[n] if n<len(names) else "other"
                    return {"observations":len(rows),"ranked_inputs":[{"frame_rank":x[1],"operation":category(ops,x[2]),
                        "left_origin":category(origins,x[3]),"left_mapped_load_category":category(memory,x[4]),
                        "right_origin":category(origins,x[5]),"right_mapped_load_category":category(memory,x[6])} for x in rows]}
                report["native_literal_branch_operands"]={"all":branch_operand_summary(literal_branch_operands),"before_first_error_sample":branch_operand_summary(lbo_before)}
                lbr_before=[x for x in literal_branch_ram if first_error is not None and origin is not None and x[0]<=origin+first_error]
                def branch_ram_summary(rows):
                    writers=("unobserved","register_store","memory_copy","other_translated_store","mixed")
                    memory=("unobserved","nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    def category(names,n):return names[n] if n<len(names) else "other"
                    return {"observations":len(rows),"ranked_inputs":[{"frame_rank":x[1],
                        "left_ram_writer":category(writers,x[2]),"left_possible_earlier_source":category(memory,x[3]),
                        "right_ram_writer":category(writers,x[4]),"right_possible_earlier_source":category(memory,x[5])} for x in rows]}
                report["native_literal_branch_ram"]={"all":branch_ram_summary(literal_branch_ram),"before_first_error_sample":branch_ram_summary(lbr_before)}
                before_cgu=[x for x in cgu_samples if first_error is not None and origin is not None and x[0]<=origin+first_error]
                report["native_cgu"]={"candidate_enabled":os.environ.get("EGOLD_CGU_PLL52")=="1",
                    "pll_enabled_before_error":any(x[1] for x in before_cgu),
                    "dsp_pll_selected_before_error":any(x[2] for x in before_cgu),
                    "observed_core_hz_before_error":sorted(set(x[4] for x in before_cgu)),
                    "config_samples_before_error":len(before_cgu)}
                names=("none","setup","confirm","busy")
                totals_upper={};before_upper={}
                for ns,phase in nor_upper:
                    key=names[phase]
                    totals_upper[key]=totals_upper.get(key,0)+1
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        before_upper[key]=before_upper.get(key,0)+1
                report["native_nor_upper"]={"observed_counts":totals_upper,"before_first_error_sample":before_upper}
                lock_names=("none","set_started","global_clear_started","set_completed","global_clear_completed","invalid_sequence")
                lock_totals={};lock_before={}
                for ns,category in nor_lock:
                    key=lock_names[category];lock_totals[key]=lock_totals.get(key,0)+1
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        lock_before[key]=lock_before.get(key,0)+1
                report["native_nor_legacy_lock"]={"observed_counts":lock_totals,"before_first_error_sample":lock_before}
                division_forms=("none","div","divu","divl","divlu")
                division_kinds=("valid","zero_divisor","overflow")
                division_total={};division_before={}
                for ns,form,cat,count in division_samples:
                    key=division_forms[form]+"_"+division_kinds[cat]
                    division_total[key]=max(count,division_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        division_before[key]=max(count,division_before.get(key,0))
                report["native_c166_divisions"]={"observed_counts_lower_bounds":division_total,"before_first_error_sample_lower_bounds":division_before}
                scu_id_names=("scu_id","idmem2","idmem","idchip","idmanuf","emulator_id")
                scu_id_total={};scu_id_before={}
                for ns,kind,count in scu_ident_samples:
                    key=scu_id_names[kind]
                    scu_id_total[key]=max(count,scu_id_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        scu_id_before[key]=max(count,scu_id_before.get(key,0))
                report["native_scu_identification"]={"observed_counts_lower_bounds":scu_id_total,"before_first_error_sample_lower_bounds":scu_id_before}
                idchip_path_names=("same_instruction_load","possible_gpr_input_ancestor","possible_ram_input_ancestor")
                idchip_path_total={};idchip_path_before={}
                for ns,group,count in idchip_path_samples:
                    key=idchip_path_names[group]
                    idchip_path_total[key]=max(count,idchip_path_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        idchip_path_before[key]=max(count,idchip_path_before.get(key,0))
                report["native_idchip_path"]={"observed_branch_counts_lower_bounds":idchip_path_total,"before_first_error_sample_lower_bounds":idchip_path_before}
                idchip_shape_ops=("unknown","add","addc","sub","subc","xor","and","or","compare")
                idchip_shape_origins=("unknown","immediate","register_copy","direct_memory","indirect_memory","postincrement_memory","displaced_memory","memory_to_memory","alu","bit","shift","pointer_increment","direct_sfr")
                def idchip_time_bucket(ns):
                    if origin is None:return "unknown"
                    dt=ns-origin
                    if dt<0:return "before_key_hold"
                    if dt<10000000:return "first_10ms"
                    if dt<100000000:return "10_to_100ms"
                    if dt<500000000:return "100_to_500ms"
                    return "after_500ms"
                def idchip_shape_category(names,n):return names[n] if n<len(names) else 'other'
                shape_rows=[]
                for ns,op,left,right,la,ra,gap in idchip_shapes[:8]:
                    shape_rows.append({"time_bucket":idchip_time_bucket(ns),
                        "before_first_error":first_error is not None and origin is not None and ns<=origin+first_error,
                        "flag_operation":idchip_shape_category(idchip_shape_ops,op),
                        "left_origin":idchip_shape_category(idchip_shape_origins,left),"right_origin":idchip_shape_category(idchip_shape_origins,right),
                        "left_possible_prior_alu":idchip_shape_category(idchip_shape_ops,la),"right_possible_prior_alu":idchip_shape_category(idchip_shape_ops,ra),
                        "flag_instruction_gap_capped64":gap})
                follow_names=("ram","nor","mapped_io_or_unassigned","untranslated")
                follow_total={};follow_before={}
                for ns,group,count in idchip_follow_stores:
                    key=follow_names[group];follow_total[key]=max(count,follow_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        follow_before[key]=max(count,follow_before.get(key,0))
                report["native_idchip_branch_shape"]={"retained_shapes":shape_rows,
                    "nearby_same_frame_store_counts_lower_bounds":follow_total,
                    "before_first_error_store_counts_lower_bounds":follow_before}



                near_names=("marked_byte_stores","first_observed_read","repeat_observed_read","overwritten_before_observed_read","register_store_bytes","explicit_push_bytes","memory_to_memory_store_bytes","other_store_bytes","register_store_first_read","explicit_push_first_read","memory_to_memory_first_read","other_store_first_read","implicit_stack_bytes","implicit_stack_first_read")
                near_totals={};near_before={}
                for ns,group,count in idchip_near_ram:
                    key=near_names[group];near_totals[key]=max(count,near_totals.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        near_before[key]=max(count,near_before.get(key,0))
                report["native_idchip_near_ram"]={"observed_counts_lower_bounds":near_totals,"before_first_error_sample_lower_bounds":near_before}
                pec_names=("internal_or_sfr_source","xbus_ram_source","external_ram_source","other_source","internal_or_sfr_target","xbus_ram_target","external_ram_target","other_target")
                pec_total={};pec_before={}
                for ns,group,count in pec_bus:
                    key=pec_names[group];pec_total[key]=max(count,pec_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        pec_before[key]=max(count,pec_before.get(key,0))
                report["native_pec_bus"]={"observation_enabled":os.environ.get("EGOLD_PEC_BUS_OBSERVE")=="1",
                    "observed_counts_lower_bounds":pec_total,"before_first_error_sample_lower_bounds":pec_before}
                ebu_total={};ebu_before={}
                for ns,clocks,charged,count in ebu_cs2_reads:
                    key=("charged_" if charged else "observed_")+str(clocks)+"_clocks"
                    ebu_total[key]=max(count,ebu_total.get(key,0))
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        ebu_before[key]=max(count,ebu_before.get(key,0))
                report["native_ebu_cs2_reads"]={"candidate_enabled":os.environ.get("EGOLD_EBU_CS2_READ_CYCLES")=="1",
                    "observed_counts_lower_bounds":ebu_total,"before_first_error_sample_lower_bounds":ebu_before}
                sim_totals={};sim_before={}
                sim_keys=("control","status","config","data")
                for ns,group,write,count in sim_samples:
                    key=sim_keys[group]+("_write" if write else "_read")
                    sim_totals[key]=count
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        sim_before[key]=count
                report["native_sim"]={"candidate_enabled":os.environ.get("EGOLD_NO_CARD_SIM")=="1",
                    "observed_counts_lower_bounds":sim_totals,"before_first_error_sample_lower_bounds":sim_before}
                totals={};pre_error={}
                keys=("counter","config","ram","event")
                for ns,group,write,count in tpu_samples:
                    key=keys[group]+("_write" if write else "_read")
                    totals[key]=count
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        pre_error[key]=count
                report["native_tpu"]={"observed_counts_lower_bounds":totals,"before_first_error_sample_lower_bounds":pre_error}
                if first_error is not None and origin is not None and snapshots:
                    before=[x for x in snapshots if x.get("absolute_ns",0)<=origin+first_error]
                    if before:
                        report["native_dsp_model"]["last_before_error_sample"]=before[-1]
                        report["native_dsp_model"]["first_error_sample_ns"]=first_error
                report["unchanged_image"]=flash.read_bytes()==original
            elif lcd_calls''',1)
a='    return {"unchanged_image":report.get("unchanged_image") is True and report.get("sha256")==FW24,'
assert s.count(a)==1
s=s.replace(a,'    return {"native_flash_profile":report.get("native_flash_profile"),\n        "native_dsp_model":report.get("native_dsp_model",{}),\n        "native_tpu":report.get("native_tpu",{}),\n        "native_cgu":report.get("native_cgu",{}),\n        "native_sim":report.get("native_sim",{}),\n        "native_nor_upper":report.get("native_nor_upper",{}),\n        "native_nor_legacy_lock":report.get("native_nor_legacy_lock",{}),\n        "native_c166_divisions":report.get("native_c166_divisions",{}),\n        "native_scu_identification":report.get("native_scu_identification",{}),\n        "native_idchip_path":report.get("native_idchip_path",{}),\n        "native_idchip_branch_shape":report.get("native_idchip_branch_shape",{}),\n        "native_idchip_near_ram":report.get("native_idchip_near_ram",{}),\n        "native_pec_bus":report.get("native_pec_bus",{}),\n        "native_ebu_cs2_reads":report.get("native_ebu_cs2_reads",{}),\n        "native_literal":report.get("native_literal",{}),\n        "native_literal_context":report.get("native_literal_context",{}),\n        "native_literal_pointer":report.get("native_literal_pointer",{}),\n        "native_literal_origin":report.get("native_literal_origin",{}),\n        "native_literal_lineage":report.get("native_literal_lineage",{}),\n        "native_literal_alu":report.get("native_literal_alu",{}),\n        "native_literal_destination":report.get("native_literal_destination",{}),\n        "native_literal_consumer":report.get("native_literal_consumer",{}),\n        "native_literal_second":report.get("native_literal_second",{}),\n        "native_literal_branches":report.get("native_literal_branches",{}),\n        "native_literal_branch_operands":report.get("native_literal_branch_operands",{}),\n        "native_literal_branch_ram":report.get("native_literal_branch_ram",{}),\n        "unchanged_image":report.get("unchanged_image") is True and report.get("sha256")==FW24,',1)
a='        if lcd_calls and lcd_ram_control and lcd_nor_categories:env["EGOLD_DISPLAY_NOR_CATEGORIES"]="1"'
assert s.count(a)==1
s=s.replace(a,a+'\n        if screen_acceptance and os.environ.get("EGOLD_ST_NOR_LIFECYCLE")=="1":env["EGOLD_DISPLAY_NOR_CATEGORIES"]="1"',1)
a='                snapshots=[];tpu_samples=[];'
assert s.count(a)==1
s=s.replace(a,'                lifecycle={};st_ordinary={};st_lock={};st_phases={};pmic_off={};wdog_edges=[];wdog_gpio=[];nor_query={};nor_first={};nor_query_stage={};first_buffer={};after_buffer=[];before_buffer=[];buffer_invariant={};buffer_reads=[];buffer_group4=None;board_events=[];snapshots=[];tpu_samples=[];',1)
a='                            if line.strip()=="egold-public-literal-ready":literal_ready=True'
assert s.count(a)==1
s=s.replace(a,a+'''
                            st_phase=re.fullmatch(r"egold-st-command-phase category=([1-4])\\s*",line)
                            if st_phase:
                                key=("idle_read_command","busy_read_command","program_setup","program_confirm")[int(st_phase.group(1))-1]
                                st_phases[key]=st_phases.get(key,0)+1
                            bp_evt=re.fullmatch(r"egold-board-(port|keypad|p7bit|p73state) ns=(-?\\d+) category=(\\d+) count=(\\d+)\\s*",line)
                            if bp_evt:board_events.append((bp_evt.group(1),*map(int,bp_evt.groups()[1:])))
                            bg_evt=re.fullmatch(r"egold-first-buffer-group4 compatible=([01])\\s*",line)
                            if bg_evt:buffer_group4=bg_evt.group(1)=="1"
                            bi_evt=re.fullmatch(r"egold-first-buffer-invariant targets=(\\d+) committed=(\\d+) exact=(\\d+) impossible=(\\d+) bad_and=(\\d+)\\s*",line)
                            if bi_evt:
                                buffer_invariant.update(zip(("targets","committed","exact_requested_match","requires_zero_to_one","bad_nor_and"),map(int,bi_evt.groups())))
                            br_evt=re.fullmatch(r"egold-first-buffer-array-read category=([01]) coverage=(\\d+)\\s*",line)
                            if br_evt and len(buffer_reads)<64:
                                buffer_reads.append(tuple(map(int,br_evt.groups())))
                            bb_evt=re.fullmatch(r"egold-before-first-buffer category=(20|1[0-9]|[0-9])\\s*",line)
                            if bb_evt and len(before_buffer)<64:
                                before_buffer.append(("status_ready","status_busy","status_error","read_array_command","read_status_command","clear_status_command","electronic_signature_command","program_setup_command","other_idle_command","other_phase","cfi_query_command","control_setup_command","configuration_confirm","sts_configuration_command","suspend_command","resume_command","amd_reset_command","zero_idle_command","erase_setup_command","public_query_read","other_query_read")[int(bb_evt.group(1))])
                            ab_evt=re.fullmatch(r"egold-after-first-buffer category=(20|1[0-9]|[0-9])\\s*",line)
                            if ab_evt and len(after_buffer)<32:
                                after_buffer.append(("status_ready","status_busy","status_error","read_array_command","read_status_command","clear_status_command","electronic_signature_command","program_setup_command","other_idle_command","other_phase","cfi_query_command","control_setup_command","configuration_confirm","sts_configuration_command","suspend_command","resume_command","amd_reset_command","zero_idle_command","erase_setup_command","public_query_read","other_query_read")[int(ab_evt.group(1))])
                            fb_start=re.fullmatch(r"egold-first-buffer-start words=(\\d+) planned_ns=(\\d+)\\s*",line)
                            if fb_start:
                                first_buffer.update(zip(("words","planned_ns"),map(int,fb_start.groups())))
                            fb_end=re.fullmatch(r"egold-first-buffer-complete polls=(\\d+) duration_ns=(\\d+) last_busy_gap_ns=(-?\\d+)\\s*",line)
                            if fb_end:
                                first_buffer.update(zip(("busy_polls","duration_ns","last_busy_gap_ns"),map(int,fb_end.groups())))
                            nq_evt=re.fullmatch(r"egold-nor-query-class category=([0-6]) count=(\\d+)\\s*",line)
                            if nq_evt:
                                key=("manufacturer_id","device_id","common_query","extended_query","status_ready","status_busy","status_error")[int(nq_evt.group(1))]
                                nor_query[key]=max(nor_query.get(key,0),int(nq_evt.group(2)))
                                stage='after_first_complete' if 'complete' in nor_first else 'before_first_complete'
                                by_stage=nor_query_stage.setdefault(stage,{})
                                by_stage[key]=max(by_stage.get(key,0),int(nq_evt.group(2)))
                            wg_evt=re.fullmatch(r"egold-pmic-wdog-gpio ns=(-?\\d+) category=([1-4])\\s*",line)
                            if wg_evt and len(wdog_gpio)<128:
                                wdog_gpio.append(tuple(map(int,wg_evt.groups())))
                            wd_evt=re.fullmatch(r"egold-pmic-wdog-edge ns=(-?\\d+) interval_ns=(-?\\d+)\\s*",line)
                            if wd_evt and len(wdog_edges)<64:
                                wdog_edges.append(tuple(map(int,wd_evt.groups())))
                            power_evt=re.fullmatch(r"egold-pmic-power-off category=([0-2])\\s*",line)
                            if power_evt:
                                key=("other","watchdog_early","watchdog_late")[int(power_evt.group(1))]
                                pmic_off[key]=pmic_off.get(key,0)+1
                            sl_evt=re.fullmatch(r"egold-st-lock category=([0-7])\\s*",line)
                            if sl_evt:
                                key=("protect_request","protect_start","unprotect_start","protect_complete","unprotect_complete","sequence_error","unprotect_request","busy_command_ignored")[int(sl_evt.group(1))]
                                st_lock[key]=st_lock.get(key,0)+1
                            st_evt=re.fullmatch(r"egold-st-ordinary category=([012])\\s*",line)
                            if st_evt:
                                key=("busy_ff_ignored","cross_page_rejected","oversize_rejected")[int(st_evt.group(1))]
                                st_ordinary[key]=st_ordinary.get(key,0)+1
                            nor_evt=re.fullmatch(r"egold-display-nor ns=(-?\\d+) event=(setup|submit|complete) failed=([01])\\s*",line)
                            if nor_evt:
                                key=nor_evt.group(2)+("_failed" if nor_evt.group(3)=="1" else "_ok")
                                lifecycle[key]=lifecycle.get(key,0)+1
                                if nor_evt.group(3)=='0':nor_first.setdefault(nor_evt.group(2),int(nor_evt.group(1)))''',1)
a='                report["native_dsp_model"]={"startups":0,"halted":False}'
# Store only fixed totals after the scan.
a='                report["native_ebu_cs2_reads"]={"candidate_enabled"'
assert s.count(a)==1
s=s.replace(a,'                report["native_st_nor_lifecycle"]={"enabled":os.environ.get("EGOLD_ST_NOR_LIFECYCLE")=="1","counts":lifecycle,"ordinary_candidate_enabled":os.environ.get("EGOLD_ST_LW064D_ORDINARY")=="1","ordinary_corrections":st_ordinary,"lock_candidate_enabled":os.environ.get("EGOLD_ST_LW064D_LOCK")=="1","ordinary_lock_events":st_lock,"shutdown_observer_enabled":os.environ.get("EGOLD_ST_SHUTDOWN_OBSERVE")=="1","upper_command_phase_counts":st_phases,"pmic_power_off_counts":pmic_off,"wdog_intervals_ns":[interval for _,interval in wdog_edges if interval>=0],"wdog_edge_count_lower_bound":len(wdog_edges),"public_nor_read_counts_lower_bound":nor_query,"first_buffer":first_buffer,"after_first_buffer_classes":after_buffer,"before_first_buffer_classes":before_buffer,"first_buffer_program_invariant":buffer_invariant,"first_buffer_contiguous_aligned_group4":buffer_group4,"first_buffer_array_read_summary":{"bounded_mmio_reads":len(buffer_reads),"target_overlap_reads":sum(x[0] for x in buffer_reads),"unique_target_words_observed":max((x[1] for x in buffer_reads),default=0)},"t192_candidate_enabled":os.environ.get("EGOLD_ST_LW064D_T192")=="1","public_nor_read_cumulative_bounds_by_first_completion":nor_query_stage,"first_setup_to_submit_ns":nor_first["submit"]-nor_first["setup"] if "setup" in nor_first and "submit" in nor_first else None,"first_submit_to_complete_ns":nor_first["complete"]-nor_first["submit"] if "submit" in nor_first and "complete" in nor_first else None,"wdog_edge_origins":[("unmatched","port_data","port_direction","port_data_and_direction","port_reset")[next((cat for stamp,cat in reversed(wdog_gpio) if stamp==ns),0)] for ns,_ in wdog_edges]}\n'+a,1)
a='        "native_ebu_cs2_reads":report.get("native_ebu_cs2_reads",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_st_nor_lifecycle":report.get("native_st_nor_lifecycle",{}),',1)
a="            report['process_exit_before_cleanup']=natural_exit"
assert s.count(a)==1
s=s.replace(a,a+'\n            report["qmp_shutdown_causes"]=sorted(getattr(locals().get("q"),"shutdown_causes",()))',1)
a='        "native_st_nor_lifecycle":report.get("native_st_nor_lifecycle",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "qmp_shutdown_causes":report.get("qmp_shutdown_causes",[]),',1)
# The Windows signature experiment needs only allowlisted structural
# observations. Suppress the generic register sequence and frame samples.
a='                if debug.exists():\n                    with debug.open("r",encoding="utf-8",errors="replace") as stream:\n                        for line in stream:\n                            if line.strip()=="egold-public-literal-ready":literal_ready=True'
assert s.count(a)==1
s=s.replace(a,'                from nor_signature_trace import SignatureTrace\n                signatures=SignatureTrace()\n'+a+'\n                            signatures.observe(line)',1)
a='                report["native_st_nor_lifecycle"]='
assert s.count(a)==1
s=s.replace(a,'                report["signature_trace"]=signatures.summary(nor_first.get("setup"),nor_first.get("complete"),wdog_edges)\n'+a,1)
a='        "native_st_nor_lifecycle":report.get("native_st_nor_lifecycle",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "signature_trace":report.get("signature_trace",{}),',1)
a='        "frame_samples":rows,"public_cc7_codes":codes,'
assert s.count(a)==1
s=s.replace(a,'        "sample_count":len(rows),',1)
a='    s=json.dumps(results,indent=2);x.report.write_text(s+"\\n",encoding="utf-8");print(s)'
assert s.count(a)==1
s=s.replace(a,a.removesuffix(";print(s)"),1)
a='                report["native_st_nor_lifecycle"]='
assert s.count(a)==1
s=s.replace(a,'''                board_total={};board_before={};board_before_nor={};board_after_nor={}
                for group,ns,cat,count in board_events:
                    names=("P3_read","P4_read","P6_read","P7_read","P8_read","DP7_read","DP8_read","P7_write","DP7_write") if group=="port" else ("keypad_input_power_held","keypad_input_released","keypad_output_read","keypad_output_all_low","keypad_output_all_high","keypad_output_mixed")
                    if group=="p7bit":names=tuple(f"P7_bit_test_{bit}" for bit in range(16))
                    if group=="p73state":names=tuple(f"P73_{direction}_mux{mux}_{level}" for direction in ("input","output") for mux in range(4) for level in ("floating","low","high"))
                    if cat>=len(names):continue
                    k=names[cat]
                    board_total[k]=max(board_total.get(k,0),count)
                    if "setup" in nor_first:
                        if ns<=nor_first["setup"]:board_before_nor[k]=max(board_before_nor.get(k,0),count)
                        else:board_after_nor[k]=board_after_nor.get(k,0)+1
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        board_before[k]=max(board_before.get(k,0),count)
                report["native_c55_board_access"]={"enabled":os.environ.get("EGOLD_C55_BOARD_OBSERVE")=="1","rx_idle_peer_enabled":os.environ.get("EGOLD_C55_RX_IDLE_PEER")=="1","observed_counts_lower_bounds":board_total,"before_first_error_sample_lower_bounds":board_before,"before_first_nor_setup_lower_bounds":board_before_nor,"after_first_nor_setup_counter_events":board_after_nor}
'''+a,1)
a='        "native_st_nor_lifecycle":report.get("native_st_nor_lifecycle",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_c55_board_access":report.get("native_c55_board_access",{}),',1)
# A normal external idle UART peer, not a firmware condition override.
a='        config=board.read_text(encoding="utf-8")'
assert s.count(a)==1
s=s.replace(a,a+'''
        if os.environ.get("EGOLD_C55_RX_IDLE_PEER")=="1":
            if not c55_sram_cs2 or not native_flash or os.environ.get("EGOLD_C55_ST_LW064D")!="1":
                raise ValueError("Idle UART peer test restricted to the corrected C55 hardware profile")
            assert config.count('P7_3 = "RX"')==1 and config.count("[gpio.pull-resistors]")==1
            assert not any(line.strip().startswith("RX =") for line in config.splitlines())
            config=config.replace("[gpio.pull-resistors]","[gpio.pull-resistors]\\nRX = 1",1)
''',1)
# Isolated RF RAM storage candidate and fixed public TPU event outcome counters.
a="        stderr=root/'private-stderr.log'"
assert s.count(a)==1
s=s.replace(a,'''        if os.environ.get("EGOLD_TPU_RFRAM")=="1":
            if not c55_sram_cs2 or os.environ.get("EGOLD_C55_ST_LW064D")!="1":
                raise ValueError("RF RAM candidate restricted to corrected ST C55 profile")
            cmd+=["-global","pmb7850-tpu.egold-rfram=on"]
        if os.environ.get("EGOLD_TPU_TGERB_NO_RESET")=="1":
            if not c55_sram_cs2 or os.environ.get("EGOLD_C55_ST_LW064D")!="1":
                raise ValueError("TGERB candidate restricted to corrected ST C55 profile")
            cmd+=["-global","pmb7850-tpu.egold-tgerb-no-counter-reset=on"]
        if os.environ.get("EGOLD_TPU_CODE11_GP2")=="1":
            if not c55_sram_cs2 or os.environ.get("EGOLD_C55_ST_LW064D")!="1":
                raise ValueError("GP2 candidate restricted to corrected ST C55 profile")
            cmd+=["-global","pmb7850-tpu.egold-code11-gp2=on"]
        if os.environ.get("EGOLD_TPU_COMPARE1_FDIS")=="1":
            if not c55_sram_cs2 or os.environ.get("EGOLD_C55_ST_LW064D")!="1":
                raise ValueError("Compare1 candidate restricted to corrected ST C55 profile")
            cmd+=["-global","pmb7850-tpu.egold-compare1-fdis-independent=on"]
'''+a,1)
a="board_events=[];snapshots=[];"
assert s.count(a)==1
s=s.replace(a,"board_events=[];rf_events=[];snapshots=[];",1)
a="                            if bp_evt:board_events.append((bp_evt.group(1),*map(int,bp_evt.groups()[1:])))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            rf_evt=re.fullmatch(r"egold-tpu-(rfram|event-outcome|event-detail) ns=(-?\d+) category=(\d+) count=(\d+)\s*",line)
                            if rf_evt:rf_events.append((rf_evt.group(1),*map(int,rf_evt.groups()[1:])))
''',1)
a='                report["native_c55_board_access"]='
assert s.count(a)==1
s=s.replace(a,'''                rf_total={};rf_before={};rf_before_nor={}
                for group,ns,cat,count in rf_events:
                    names=("rfram_write","rfram_read_before_write","rfram_read_after_write") if group=="rfram" else ("event_forwarded","event_unknown_nonzero","event_past","event_none_no_receiver","event_none_receiver","tgerb_live_bit0_write","tgerb_stopped_bit0_write")
                    if group=="event-detail":names=tuple(f"decoder_class_{i}" for i in range(32))+("event_first_word_nonzero","event_low_control_field_nonzero","event_time_top_bit_set","event_high_control_field_nonzero","code11_exi6_disabled_or_a","code11_exi6_direct_b_enabled","code11_exi6_combined_enabled","code11_gp2_candidate_pulses","compare1_fdis_set","compare1_fdis_clear_ic65_enabled","compare1_fdis_clear_ic65_disabled","compare1_candidate_pulses","fdis_set_transition","fdis_clear_transition","frame_skip_nonzero")
                    if cat>=len(names):continue
                    k=names[cat];rf_total[k]=max(rf_total.get(k,0),count)
                    if first_error is not None and origin is not None and ns<=origin+first_error:
                        rf_before[k]=max(rf_before.get(k,0),count)
                    if "setup" in nor_first and ns<=nor_first["setup"]:
                        rf_before_nor[k]=max(rf_before_nor.get(k,0),count)
                report["native_tpu_rf"]={"enabled":os.environ.get("EGOLD_TPU_RF_OBSERVE")=="1","rfram_candidate_enabled":os.environ.get("EGOLD_TPU_RFRAM")=="1","tgerb_candidate_enabled":os.environ.get("EGOLD_TPU_TGERB_NO_RESET")=="1","gp2_candidate_enabled":os.environ.get("EGOLD_TPU_CODE11_GP2")=="1","compare1_candidate_enabled":os.environ.get("EGOLD_TPU_COMPARE1_FDIS")=="1","observed_counts_lower_bounds":rf_total,"before_first_error_sample_lower_bounds":rf_before,"before_first_nor_setup_lower_bounds":rf_before_nor}
'''+a,1)
a='        "native_c55_board_access":report.get("native_c55_board_access",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_tpu_rf":report.get("native_tpu_rf",{}),',1)
# All ordinary ST array programs: exact counts and invariants only.
a="board_events=[];rf_events=[];snapshots=[];"
assert s.count(a)==1
s=s.replace(a,"board_events=[];rf_events=[];ordinary_program_events=[];ordinary_program_limit=False;snapshots=[];",1)
a="                            if rf_evt:rf_events.append((rf_evt.group(1),*map(int,rf_evt.groups()[1:])))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            op=re.fullmatch(r"egold-ordinary-program ns=(-?\d+) size=([12]) exact=([01]) impossible=([01]) bad_and=([01])\s*",line)
                            if op:ordinary_program_events.append(tuple(map(int,op.groups())))
                            if line.strip()=="egold-ordinary-program-limit":ordinary_program_limit=True
''',1)
a='                report["native_tpu_rf"]='
assert s.count(a)==1
s=s.replace(a,'''                def ordinary_summary(items):
                    return {"program_words_or_bytes":len(items),"word_writes":sum(size==2 for _,size,_,_,_ in items),"byte_writes":sum(size==1 for _,size,_,_,_ in items),"exact_requested":sum(exact for _,_,exact,_,_ in items),"requires_zero_to_one":sum(impossible for _,_,_,impossible,_ in items),"bad_nor_and":sum(bad for _,_,_,_,bad in items)}
                ordinary_before=[row for row in ordinary_program_events if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_st_all_programs"]={"enabled":os.environ.get("EGOLD_ST_ALL_PROGRAM_VERIFY")=="1","at_limit":ordinary_program_limit,"total":ordinary_summary(ordinary_program_events),"before_first_error_sample":ordinary_summary(ordinary_before)}
'''+a,1)
a='        "native_tpu_rf":report.get("native_tpu_rf",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_st_all_programs":report.get("native_st_all_programs",{}),',1)
# Fixed source-form categories for earlier RAM writers on literal-path branches.
a="literal_branch_operands=[];literal_branch_ram=[]"
assert s.count(a)==1
s=s.replace(a,a+";literal_ram_forms=[]",1)
a="                            if lbr:literal_branch_ram.append(tuple(map(int,lbr.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            lrf=re.fullmatch(r"egold-public-literal-ram-forms ns=(-?\d+) rank=(\d+) left=(\d+) lefttype=(\d+) right=(\d+) righttype=(\d+)\s*",line)
                            if lrf:literal_ram_forms.append(tuple(map(int,lrf.groups())))
''',1)
a='                report["native_literal_branch_ram"]='
assert s.count(a)==1
s=s.replace(a,'''                def ram_forms_summary(rows):
                    kinds=forms+("direct_sfr",)
                    types=("unobserved","explicit_register_store","explicit_push","memory_copy","other_store","implicit_stack")
                    def cat(names,n):return "mixed" if n==15 else names[n] if n<len(names) else "other"
                    return {"observations":len(rows),"ranked_inputs":[{"frame_rank":rank,"left_source_form":cat(kinds,left),"left_store_type":cat(types,lt),"right_source_form":cat(kinds,right),"right_store_type":cat(types,rt)} for _,rank,left,lt,right,rt in rows]}
                rf_before=[row for row in literal_ram_forms if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_literal_ram_forms"]={"all":ram_forms_summary(literal_ram_forms),"before_first_error_sample":ram_forms_summary(rf_before)}
'''+a,1)
a='"native_literal_branch_ram":report.get("native_literal_branch_ram",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_literal_ram_forms":report.get("native_literal_ram_forms",{}),',1)
# Wider same-parent conditional ancestry: bounded fixed class counts.
a="literal_branch_ram=[];literal_ram_forms=[]"
assert s.count(a)==1
s=s.replace(a,a+";literal_ram_scan=[]",1)
a="                            if lrf:literal_ram_forms.append(tuple(map(int,lrf.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            lrs=re.fullmatch(r"egold-public-literal-ram-scan ns=(-?\d+) rank=(\d+) all=(\d+) mem=(\d+) nor=(\d+) ram=(\d+) io=(\d+) idchip=(\d+) mixed=(\d+) immediate_ram=(\d+) nearest=(\d+)\s*",line)
                            if lrs:literal_ram_scan.append(tuple(map(int,lrs.groups())))
''',1)
a='                report["native_literal_ram_forms"]='
assert s.count(a)==1
s=s.replace(a,'''                def scan_summary(rows):
                    categories=("nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    return {"observations":len(rows),"ranks":[{"frame_rank":rank,"conditionals_seen":all_count,"mapped_memory_conditionals":mem,"nor_ancestry":nor,"ram_ancestry":ram,"io_ancestry":io,"idchip_ancestry":idchip,"mixed_ancestry":mix,"local_immediate_ram_candidates":local,"nearest_nonlocal_categories":[name for i,name in enumerate(categories,1) if nearest&(1<<i)]} for _,rank,all_count,mem,nor,ram,io,idchip,mix,local,nearest in rows]}
                scan_before=[row for row in literal_ram_scan if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_literal_ram_scan"]={"before_first_error_sample":scan_summary(scan_before),"all":scan_summary(literal_ram_scan)}
'''+a,1)
a='"native_literal_ram_forms":report.get("native_literal_ram_forms",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_literal_ram_scan":report.get("native_literal_ram_scan",{}),',1)
# Count forward, backward and unresolved NOR-derived control-flow categories.
a="literal_ram_forms=[];literal_ram_scan=[]"
assert s.count(a)==1
s=s.replace(a,a+";literal_nor_shape=[]",1)
a="                            if lrs:literal_ram_scan.append(tuple(map(int,lrs.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            lns=re.fullmatch(r"egold-public-literal-nor-shape ns=(-?\d+) rank=(\d+) forward=(\d+) backward=(\d+) other=(\d+) forward_taken=(\d+) candidate=(\d+) direction=(\d+) op=(\d+) left=(\d+) lm=(\d+) right=(\d+) rm=(\d+)\s*",line)
                            if lns:literal_nor_shape.append(tuple(map(int,lns.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def nor_shape_summary(rows):
                    dirs=("unknown","forward","backward","other")
                    ops=("unknown","add","add_carry","subtract","subtract_carry","xor","and","or","compare")
                    memory=("none","nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    origins=forms+("direct_sfr",)
                    def cat(names,n):return names[n] if n<len(names) else "other"
                    return {"ranks":[{"frame_rank":rank,"nor_forward":forward,"nor_backward":backward,"nor_other":other,"nor_forward_taken":taken,"nearest_nonbackward_seen":bool(candidate),"nearest_nonbackward_direction":cat(dirs,di),"operation":cat(ops,op),"left_origin":cat(origins,left),"left_memory":cat(memory,lm),"right_origin":cat(origins,right),"right_memory":cat(memory,rm)} for _,rank,forward,backward,other,taken,candidate,di,op,left,lm,right,rm in rows]}
                ns_before=[row for row in literal_nor_shape if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_literal_nor_shape"]={"before_first_error_sample":nor_shape_summary(ns_before)}
'''+a,1)
a='"native_literal_ram_scan":report.get("native_literal_ram_scan",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_literal_nor_shape":report.get("native_literal_nor_shape",{}),',1)
# Fixed measured instruction classes: no code addresses or operand values.
a="literal_ram_scan=[];literal_nor_shape=[]"
assert s.count(a)==1
s=s.replace(a,a+";fetch_ram_cycles=[]",1)
a="                            if lns:literal_nor_shape.append(tuple(map(int,lns.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            frc=re.fullmatch(r"egold-c166-fetch-ram ns=(-?\d+) region=([12]) kind=([01]) extra=([12]) charged=([01]) count=(\d+)\s*",line)
                            if frc:fetch_ram_cycles.append(tuple(map(int,frc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def fetch_ram_bounds(rows):
                    out={}
                    for _,region,kind,extra,charged,count in rows:
                        key=("iram" if region==1 else "xbus")+"_"+("add_rr" if kind==0 else "mov_immediate")+("_charged" if charged else "_observed")
                        out[key]=max(out.get(key,0),count)
                    return out
                fetch_before=[row for row in fetch_ram_cycles if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_fetch_ram_cycles"]={"candidate_enabled":os.environ.get("EGOLD_C166_FETCH_RAM_CYCLES")=="1","observed_counts_lower_bounds":fetch_ram_bounds(fetch_ram_cycles),"before_first_error_sample_lower_bounds":fetch_ram_bounds(fetch_before)}
'''+a,1)
a='"native_literal_nor_shape":report.get("native_literal_nor_shape",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_fetch_ram_cycles":report.get("native_fetch_ram_cycles",{}),',1)
# Actual DSP clock-scheduler decisions in fixed public clock categories.
a="literal_nor_shape=[];fetch_ram_cycles=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_pll_rates=[]",1)
a="                            if frc:fetch_ram_cycles.append(tuple(map(int,frc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            dpr=re.fullmatch(r"egold-dsp-pll-rate ns=(-?\d+) mode=([0-3]) hz=(13000000|26000000|39000000|78000000|104000000) documented=([01]) count=(\d+)\s*",line)
                            if dpr:dsp_pll_rates.append(tuple(map(int,dpr.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_pll_summary(rows):
                    out={}
                    modes=("oscillator_normal","oscillator_slow","pll_normal","pll_slow")
                    for _,mode,hz,documented,count in rows:
                        key=modes[mode]
                        item=out.setdefault(key,{"core_hz":hz,"documented":bool(documented),"count_lower_bound":0})
                        item["count_lower_bound"]=max(item["count_lower_bound"],count)
                    return out
                dpr_before=[row for row in dsp_pll_rates if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_pll_rates"]={"candidate_enabled":os.environ.get("EGOLD_DSP_PLL_DOCUMENTED")=="1","all":dsp_pll_summary(dsp_pll_rates),"before_first_error_sample":dsp_pll_summary(dpr_before)}
'''+a,1)
a='"native_fetch_ram_cycles":report.get("native_fetch_ram_cycles",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_pll_rates":report.get("native_dsp_pll_rates",{}),',1)
# Fixed documented MCU clock selection classes (not raw register values).
a="fetch_ram_cycles=[];dsp_pll_rates=[]"
assert s.count(a)==1
s=s.replace(a,a+";cpuh_rates=[]",1)
a="                            if dpr:dsp_pll_rates.append(tuple(map(int,dpr.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            ch=re.fullmatch(r"egold-cgu-doc-cpuh ns=(-?\d+) pll_up=([01]) connected=([01]) cpuh=([01]) input26=([01]) divider=([012]) eligible=([01]) documented=([01]) hz=(13000000|26000000|52000000)\s*",line)
                            if ch:cpuh_rates.append(tuple(map(int,ch.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def cpuh_summary(rows):
                    out={}
                    for _,pll,connected,cpuh,input26,div,eligible,documented,hz in rows:
                        key=f"pll{pll}_connected{connected}_cpuh{cpuh}_input26{input26}_divider{div}"
                        item=out.setdefault(key,{"eligible":bool(eligible),"documented":bool(documented),"core_hz":hz,"transitions":0})
                        item["transitions"]+=1
                    return out
                ch_before=[row for row in cpuh_rates if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_cpuh_rates"]={"candidate_enabled":os.environ.get("EGOLD_CGU_DOCUMENTED_CPUH")=="1","all":cpuh_summary(cpuh_rates),"before_first_error_sample":cpuh_summary(ch_before)}
'''+a,1)
a='"native_dsp_pll_rates":report.get("native_dsp_pll_rates",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_cpuh_rates":report.get("native_cpuh_rates",{}),',1)
# TPU event group eligibility categories, not raw event words.
a="dsp_pll_rates=[];cpuh_rates=[]"
assert s.count(a)==1
s=s.replace(a,a+";tpu_group_events=[]",1)
a="                            if ch:cpuh_rates.append(tuple(map(int,ch.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            tg=re.fullmatch(r"egold-tpu-group ns=(-?\d+) category=([0-9]|1[01]) count=(\d+) filtered=([01])\s*",line)
                            if tg:tpu_group_events.append(tuple(map(int,tg.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def tpu_group_summary(rows):
                    out={}
                    names=("prefetched_enabled","prefetched_disabled","skipped_disabled","due_disabled","entry_type_0","entry_type_1","entry_type_2","entry_type_3","live_enabled_latched_disabled","live_disabled_latched_enabled","lower_group_mask_changed_running","upper_group_mask_changed_running")
                    for _,cat,count,filtered in rows:
                        name=names[cat]
                        out[name]=max(out.get(name,0),count)
                    return out
                tg_before=[row for row in tpu_group_events if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_tpu_group"]={"frame_latch_enabled":os.environ.get("EGOLD_TPU_GROUP_FRAME_LATCH")=="1","candidate_enabled":os.environ.get("EGOLD_TPU_GROUP_FILTER")=="1","all_lower_bounds":tpu_group_summary(tpu_group_events),"before_first_error_sample_lower_bounds":tpu_group_summary(tg_before)}
'''+a,1)
a='"native_cpuh_rates":report.get("native_cpuh_rates",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_tpu_group":report.get("native_tpu_group",{}),',1)
# Completed TPU frame classes and selected rate, no raw event/guest data.
a="cpuh_rates=[];tpu_group_events=[]"
assert s.count(a)==1
s=s.replace(a,a+";tpu_frame_clocks=[]",1)
a="                            if tg:tpu_group_events.append(tuple(map(int,tg.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            tfc=re.fullmatch(r"egold-tpu-frame-clock ns=(-?\d+) pll=([01]) period_class=([012]) rate=(13|26) count=(\d+)\s*",line)
                            if tfc:tpu_frame_clocks.append(tuple(map(int,tfc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def frame_clock_summary(rows):
                    out={}
                    periods=("10000","20000","other")
                    for _,pll,period,rate,count in rows:
                        key=("pll_connected" if pll else "oscillator")+"_"+periods[period]
                        item=out.setdefault(key,{"rate_mhz_numerator":rate,"frames_lower_bound":0})
                        item["frames_lower_bound"]=max(item["frames_lower_bound"],count)
                    return out
                tfc_before=[row for row in tpu_frame_clocks if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_tpu_frame_clock"]={"candidate_enabled":os.environ.get("EGOLD_TPU_NORMAL_FRAME")=="1","all":frame_clock_summary(tpu_frame_clocks),"before_first_error_sample":frame_clock_summary(tfc_before)}
'''+a,1)
a='"native_tpu_group":report.get("native_tpu_group",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_tpu_frame_clock":report.get("native_tpu_frame_clock",{}),',1)
# Documented CGURST public reset field and RTC access categories.
a="tpu_group_events=[];tpu_frame_clocks=[]"
assert s.count(a)==1
s=s.replace(a,a+";cgurst_events=[]",1)
a="                            if tfc:tpu_frame_clocks.append(tuple(map(int,tfc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            cr=re.fullmatch(r"egold-cgurstat ns=(-?\d+) category=([0-9]) count=(\d+)\s*",line)
                            if cr:cgurst_events.append(tuple(map(int,cr.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def cgurst_summary(rows):
                    out={}
                    names=("sim_assert","sim_release","rtc_assert","rtc_release","read_sim_requested","read_rtc_requested","rtc_read","rtc_write","rtc_read_held","rtc_write_held")
                    for _,cat,count in rows:
                        name=names[cat]
                        out[name]=max(out.get(name,0),count)
                    first=min((ns for ns,cat,count in rows if cat==2),default=None)
                    return {"counts_lower_bounds":out,"rtc_access_after_assert_seen":first is not None and any(ns>=first and cat>=6 for ns,cat,count in rows)}
                cr_before=[row for row in cgurst_events if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_cgurstat"]={"candidate_enabled":os.environ.get("EGOLD_CGURST_RTC_RESET")=="1","all":cgurst_summary(cgurst_events),"before_first_error_sample":cgurst_summary(cr_before)}
'''+a,1)
a='"native_tpu_frame_clock":report.get("native_tpu_frame_clock",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_cgurstat":report.get("native_cgurstat",{}),',1)

# Fixed ordinary MCU accesses to unmodeled control-range groups.
a="tpu_frame_clocks=[];cgurst_events=[]"
assert s.count(a)==1
s=s.replace(a,a+";tpu_control_gap=[]",1)
a="                            if cr:cgurst_events.append(tuple(map(int,cr.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            tcg_gap=re.fullmatch(r"egold-tpu-control-gap ns=(-?\d+) group=([0-5]) write=([01]) count=(\d+)\s*",line)
                            if tcg_gap:tpu_control_gap.append(tuple(map(int,tcg_gap.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def tpu_gap_summary(rows):
                    out={}
                    names=("early_a","early_b","early_c","middle_a","middle_b","late")
                    for _,group,write,count in rows:
                        key=names[group]+("_write" if write else "_read")
                        out[key]=max(out.get(key,0),count)
                    return out
                gap_before=[row for row in tpu_control_gap if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_tpu_control_gap"]={"enabled":os.environ.get("EGOLD_TPU_CONTROL_GAP")=="1","all_lower_bounds":tpu_gap_summary(tpu_control_gap),"before_first_error_sample_lower_bounds":tpu_gap_summary(gap_before)}
'''+a,1)
a='"native_cgurstat":report.get("native_cgurstat",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_tpu_control_gap":report.get("native_tpu_control_gap",{}),',1)

# Actual voice register reads vs remaining disconnected RX sample words.
a="cgurst_events=[];tpu_control_gap=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_analog=[]",1)
a="                            if tcg_gap:tpu_control_gap.append(tuple(map(int,tcg_gap.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            da=re.fullmatch(r"egold-dsp-analog ns=(-?\d+) category=([0-6]) count=(\d+)\s*",line)
                            if da:dsp_analog.append(tuple(map(int,da.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def analog_summary(rows):
                    out={}
                    names=("voice_input_enabled_read","voice_input_disabled_read","rx_disconnected_words_written","rx_marked_word_reads","rx_first_reads_after_sample_write","rx_unread_mark_cleared_by_store","rx_read_mark_cleared_by_store")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                da_before=[row for row in dsp_analog if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_analog"]={"enabled":os.environ.get("EGOLD_DSP_ANALOG_OBSERVE")=="1","all_lower_bounds":analog_summary(dsp_analog),"before_first_error_sample_lower_bounds":analog_summary(da_before)}
'''+a,1)
a='"native_tpu_control_gap":report.get("native_tpu_control_gap",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_analog":report.get("native_dsp_analog",{}),',1)

# Exact public AFCVAL ordinary read/write categories.
a="tpu_control_gap=[];dsp_analog=[]"
assert s.count(a)==1
s=s.replace(a,a+";afc_access=[]",1)
a="                            if da:dsp_analog.append(tuple(map(int,da.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            afc=re.fullmatch(r"egold-afc-access ns=(-?\d+) category=([0-2]) count=(\d+)\s*",line)
                            if afc:afc_access.append(tuple(map(int,afc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def afc_summary(rows):
                    out={}
                    names=("read","write","read_after_write")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                afc_before=[row for row in afc_access if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_afc_access"]={"enabled":os.environ.get("EGOLD_AFC_OBSERVE")=="1","candidate_enabled":os.environ.get("EGOLD_AFC_LATCH")=="1","all_lower_bounds":afc_summary(afc_access),"before_first_error_sample_lower_bounds":afc_summary(afc_before)}
'''+a,1)
a='"native_dsp_analog":report.get("native_dsp_analog",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_afc_access":report.get("native_afc_access",{}),',1)

# Exact ordinary LPSA config/RAM and SCCU reference-input/result access classes.
a="dsp_analog=[];afc_access=[]"
assert s.count(a)==1
s=s.replace(a,a+";lpsa_sccu=[]",1)
a="                            if afc:afc_access.append(tuple(map(int,afc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            lsc=re.fullmatch(r"egold-lpsa-sccu ns=(-?\d+) category=([0-9]|10) count=(\d+)\s*",line)
                            if lsc:lpsa_sccu.append(tuple(map(int,lsc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def lpsa_sccu_summary(rows):
                    out={}
                    names=("lpsa_config_read","lpsa_config_write","lpsa_config_same_slot_read_after_write","lpsa_ram_read","lpsa_ram_write","lpsa_ram_same_word_read_after_write","sccu_refin_read","sccu_refin_write","sccu_refin_read_after_write","sccu_result_read","sccu_result_write")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                lsc_before=[row for row in lpsa_sccu if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_lpsa_sccu"]={"enabled":os.environ.get("EGOLD_LPSA_SCCU_OBSERVE")=="1","lpsa_storage":os.environ.get("EGOLD_LPSA_STORAGE")=="1","sccu_storage":os.environ.get("EGOLD_SCCU_REFIN_STORAGE")=="1","all_lower_bounds":lpsa_sccu_summary(lpsa_sccu),"before_first_error_sample_lower_bounds":lpsa_sccu_summary(lsc_before)}
'''+a,1)
a='"native_afc_access":report.get("native_afc_access",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_lpsa_sccu":report.get("native_lpsa_sccu",{}),',1)

# Documented public output-enable classes from ordinary control writes.
a="afc_access=[];lpsa_sccu=[]"
assert s.count(a)==1
s=s.replace(a,a+";lpsa_afc_enable=[]",1)
a="                            if lsc:lpsa_sccu.append(tuple(map(int,lsc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            lae=re.fullmatch(r"egold-lpsa-afc-enable ns=(-?\d+) category=([0-9]|1[0-5]) count=(\d+)\s*",line)
                            if lae:lpsa_afc_enable.append(tuple(map(int,lae.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def output_enable_summary(rows):
                    out={}
                    names=("lpsa_clock_off","lpsa_clock_on","lpsa_outputs_disabled","lpsa_outputs_enabled","lpsa_clock_and_outputs_enabled","lpsa_all_64_ram_words_before_control","lpsa_selection_write","lpsa_partial_control_write","afc_output_disabled","afc_output_enabled","afc_integral_11bit_configuration","afc_fractional_configuration","cgu_afc_clock_disabled","cgu_afc_clock_enabled","afc_output_and_clock_enabled","partial_afc_control_write")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                lae_before=[row for row in lpsa_afc_enable if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_lpsa_afc_enable"]={"enabled":os.environ.get("EGOLD_LPSA_AFC_ENABLE_OBSERVE")=="1","all_lower_bounds":output_enable_summary(lpsa_afc_enable),"before_first_error_sample_lower_bounds":output_enable_summary(lae_before)}
'''+a,1)
a='"native_lpsa_sccu":report.get("native_lpsa_sccu",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_lpsa_afc_enable":report.get("native_lpsa_afc_enable",{}),',1)

# Differential invocation comparison, bounded fixed categories only.
a="lpsa_sccu=[];lpsa_afc_enable=[]"
assert s.count(a)==1
s=s.replace(a,a+";invocation_diff=[]",1)
a="                            if lae:lpsa_afc_enable.append(tuple(map(int,lae.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            ivd=re.fullmatch(r"egold-literal-invocation-diff ns=(-?\d+) rank=(\d+) complete_same=(\d+) diverged=(\d+) prefix=(\d+) mask=(\d+) current_count=(\d+) current_truncated=([01]) prior_truncated=([01])\s*",line)
                            if ivd:invocation_diff.append(tuple(map(int,ivd.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def invocation_diff_summary(rows):
                    names=("nor","ram","io_or_unassigned","mixed_or_unknown","possible_idchip")
                    return [{"rank":rank,"completed_same_routine":same,"opposite_branch_after_matching_prefix":diverged,"longest_matching_conditional_prefix":prefix,"current_branch_origin_categories":[name for i,name in enumerate(names,1) if mask&(1<<i)],"active_branch_count":count,"active_truncated":bool(trunc),"prior_truncated":bool(prior)} for _,rank,same,diverged,prefix,mask,count,trunc,prior in rows]
                ivd_before=[row for row in invocation_diff if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_literal_invocation_diff"]={"enabled":os.environ.get("EGOLD_LITERAL_INVOCATION_DIFF")=="1","before_first_error_sample":invocation_diff_summary(ivd_before),"all":invocation_diff_summary(invocation_diff)}
'''+a,1)
a='"native_lpsa_afc_enable":report.get("native_lpsa_afc_enable",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_literal_invocation_diff":report.get("native_literal_invocation_diff",{}),',1)

# Actual public mask ROM version/hardware startup-word ancestry only.
a="lpsa_afc_enable=[];invocation_diff=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_startup_path=[]",1)
a="                            if ivd:invocation_diff.append(tuple(map(int,ivd.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            dsp_sp=re.fullmatch(r"egold-dsp-startup-path ns=(-?\d+) category=([0-9]|1[01]) count=(\d+)\s*",line)
                            if dsp_sp:dsp_startup_path.append(tuple(map(int,dsp_sp.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_startup_summary(rows):
                    out={}
                    names=("rom_version_marked_byte_reads","silicon_id_marked_byte_reads","rom_version_written_by_rom","silicon_id_written_by_rom","startup_word_marker_overwritten","conditional_direct_startup_origin","conditional_possible_register_startup_origin","conditional_possible_ram_startup_origin","conditional_compare_startup_origin","conditional_compare_with_immediate_startup_origin","conditional_possible_version_origin","conditional_possible_silicon_origin")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                dsp_sp_before=[row for row in dsp_startup_path if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_startup_path"]={"enabled":os.environ.get("EGOLD_DSP_STARTUP_PATH")=="1","before_first_error_sample_lower_bounds":dsp_startup_summary(dsp_sp_before),"all_lower_bounds":dsp_startup_summary(dsp_startup_path)}
'''+a,1)
a='"native_literal_invocation_diff":report.get("native_literal_invocation_diff",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_startup_path":report.get("native_dsp_startup_path",{}),',1)

# Fixed public CRC accelerator interface categories; key slots excluded.
a="invocation_diff=[];dsp_startup_path=[]"
assert s.count(a)==1
s=s.replace(a,a+";gea_crc=[]",1)
a="                            if dsp_sp:dsp_startup_path.append(tuple(map(int,dsp_sp.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            gea=re.fullmatch(r"egold-gea-crc ns=(-?\d+) category=([0-9]|1[0-6]) count=(\d+)\s*",line)
                            if gea:gea_crc.append(tuple(map(int,gea.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def gea_crc_summary(rows):
                    out={}
                    names=("control_read","control_write","input_read","input_write","output_read","output_write","fcs_read","fcs_write","polynomial_read","polynomial_write","neither_crc_nor_cipher","crc_only","cipher_only","crc_and_cipher","partial_control_write","initialization_requested","word_input_selected")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                gea_before=[row for row in gea_crc if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_gea_crc"]={"enabled":os.environ.get("EGOLD_GEA_CRC_OBSERVE")=="1","before_first_error_sample_lower_bounds":gea_crc_summary(gea_before),"all_lower_bounds":gea_crc_summary(gea_crc)}
'''+a,1)
a='"native_dsp_startup_path":report.get("native_dsp_startup_path",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_gea_crc":report.get("native_gea_crc",{}),',1)

# Later actual DSP shared-word origins and possible ordinary host branch ancestry.
a="dsp_startup_path=[];gea_crc=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_response_path=[]",1)
a="                            if gea:gea_crc.append(tuple(map(int,gea.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            drp=re.fullmatch(r"egold-dsp-response-path ns=(-?\d+) category=([0-9]|1[0-3]) count=(\d+)\s*",line)
                            if drp:dsp_response_path.append(tuple(map(int,drp.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_response_summary(rows):
                    out={}
                    names=("rom_shared_words_written","pram_shared_words_written","rom_origin_byte_reads","pram_origin_byte_reads","rom_first_reads_after_write","pram_first_reads_after_write","marked_word_overwritten","conditional_direct_response_origin","conditional_possible_register_response_origin","conditional_possible_ram_response_origin","conditional_compare_response_origin","conditional_compare_with_immediate_response_origin","conditional_possible_rom_response_origin","conditional_possible_pram_response_origin")
                    for _,cat,count in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),count)
                    return out
                drp_before=[row for row in dsp_response_path if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_response_path"]={"enabled":os.environ.get("EGOLD_DSP_RESPONSE_PATH")=="1","before_first_error_sample_lower_bounds":dsp_response_summary(drp_before),"all_lower_bounds":dsp_response_summary(dsp_response_path)}
'''+a,1)
a='"native_gea_crc":report.get("native_gea_crc",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_response_path":report.get("native_dsp_response_path",{}),',1)

# Direct response flag conditions: last observed public ROM command class and slot category.
a="gea_crc=[];dsp_response_path=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_response_direct=[]",1)
a="                            if drp:dsp_response_path.append(tuple(map(int,drp.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            drc=re.fullmatch(r"egold-dsp-response-direct ns=(-?\d+) command=([0-7]) slot=([1-3]) form=(\d+) condition=(\d+) count=(\d+)\s*",line)
                            if drc:dsp_response_direct.append(tuple(map(int,drc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_response_direct_summary(rows):
                    commands=("not_observed","pload","dload","branch","pread","dread","other","mixed")
                    slots=("none","header","transfer_data","mixed")
                    out={}
                    for _,command,slot,form,condition,count in rows:
                        key=(command,slot,form,condition)
                        out[key]=max(out.get(key,0),count)
                    return [{"last_observed_rom_command_class":commands[cmd],"shared_slot_class":slots[slot],"flag_form":form,"condition_class":condition,"lower_bound":n} for (cmd,slot,form,condition),n in out.items()]
                drc_before=[row for row in dsp_response_direct if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_response_direct"]={"before_first_error_sample":dsp_response_direct_summary(drc_before),"all":dsp_response_direct_summary(dsp_response_direct)}
'''+a,1)
a='"native_dsp_response_path":report.get("native_dsp_response_path",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_response_direct":report.get("native_dsp_response_direct",{}),',1)

# Strict observed command flag/pulse/DSP clear boundaries, aggregate only.
a="dsp_response_path=[];dsp_response_direct=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_tx_boundary=[]",1)
a="                            if drc:dsp_response_direct.append(tuple(map(int,drc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            txb=re.fullmatch(r"egold-dsp-tx-boundary ns=(-?\d+) phase=([0-2]) executions=(\d+) sites=(\d+) transactions=(\d+) capped=([01])\s*",line)
                            if txb:dsp_tx_boundary.append(tuple(map(int,txb.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_tx_summary(rows):
                    out={}
                    names=("unpaired","before_matching_clear","after_matching_clear")
                    for _,phase,runs,sites,tx,capped in rows:
                        out[names[phase]]={"executions_lower_bound":runs,"distinct_sites_lower_bound":sites,"distinct_transactions_lower_bound":tx,"capped":bool(capped)}
                    return out
                txb_before=[row for row in dsp_tx_boundary if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_tx_boundary"]={"enabled":os.environ.get("EGOLD_DSP_TX_BOUNDARY")=="1","before_first_error_sample":dsp_tx_summary(txb_before),"all":dsp_tx_summary(dsp_tx_boundary)}
'''+a,1)
a='"native_dsp_response_direct":report.get("native_dsp_response_direct",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_tx_boundary":report.get("native_dsp_tx_boundary",{}),',1)


# Field access roles strictly associated with a completed observed generation.
a="dsp_response_direct=[];dsp_tx_boundary=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_tx_fields=[]",1)
a="                            if txb:dsp_tx_boundary.append(tuple(map(int,txb.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            txf=re.fullmatch(r"egold-dsp-tx-fields ns=(-?\d+) host=(\d+) rom=(\d+) executions=(\d+)\s*",line)
                            if txf:dsp_tx_fields.append(tuple(map(int,txf.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_field_summary(rows):
                    names=("command_word0","header_words1_2","first_data_word3","rest_data")
                    out={}
                    for _,host,rom,n in rows:
                        out[host,rom]=max(out.get((host,rom),0),n)
                    return [{"host_field_groups_written":[name for i,name in enumerate(names) if host&(1<<i)],"rom_field_groups_read_before_response":[name for i,name in enumerate(names) if rom&(1<<i)],"executions_lower_bound":n} for (host,rom),n in out.items()]
                txf_before=[row for row in dsp_tx_fields if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_tx_fields"]={"before_first_error_sample":dsp_field_summary(txf_before),"all":dsp_field_summary(dsp_tx_fields)}
'''+a,1)
a='"native_dsp_tx_boundary":report.get("native_dsp_tx_boundary",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_tx_fields":report.get("native_dsp_tx_fields",{}),',1)


# Coarse families of actually executed public resident dispatcher targets.
a="dsp_tx_boundary=[];dsp_tx_fields=[]"
assert s.count(a)==1
s=s.replace(a,a+";dsp_public_service=[]",1)
a="                            if txf:dsp_tx_fields.append(tuple(map(int,txf.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            psc=re.fullmatch(r"egold-dsp-public-service ns=(-?\d+) category=([0-7]) count=(\d+)\s*",line)
                            if psc:dsp_public_service.append(tuple(map(int,psc.groups())))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                def dsp_public_service_summary(rows):
                    out={}
                    names=("unmatched_public_target","bounded_internal_config","modulator_config","parameter_block_copy","explicit_unavailable_stub","reset_reinitialize","other_resident_handler","pram_extension_vector")
                    for _,cat,n in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),n)
                    return out
                psc_before=[row for row in dsp_public_service if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_dsp_public_service"]={"enabled":os.environ.get("EGOLD_DSP_SERVICE_CLASS")=="1","before_first_error_sample_lower_bounds":dsp_public_service_summary(psc_before),"all_lower_bounds":dsp_public_service_summary(dsp_public_service)}
'''+a,1)
a='"native_dsp_tx_fields":report.get("native_dsp_tx_fields",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_dsp_public_service":report.get("native_dsp_public_service",{}),',1)


# Physically bounded stopped CAPCOM software timer comparison events.
a="dsp_tx_fields=[];dsp_public_service=[]"
assert s.count(a)==1
s=s.replace(a,a+";capcom_stopped=[];asc0_activity={};oak_irq_delay=[];oak_quantum=[];oak_ack=[]",1)
a="                            if psc:dsp_public_service.append(tuple(map(int,psc.groups())))"
assert s.count(a)==1
s=s.replace(a,a+r'''
                            cps=re.fullmatch(r"egold-capcom-stopped-compare ns=(-?\d+) category=([0-2]) count=(\d+)\s*",line)
                            if cps:capcom_stopped.append(tuple(map(int,cps.groups())))
                            irqdelay=re.fullmatch(r"egold-oak-irq-write-delay ns=(-?\d+) armed=(\d+) blocked=(\d+)\s*",line)
                            if irqdelay:oak_irq_delay.append(tuple(map(int,irqdelay.groups())))
                            oq=re.fullmatch(r"egold-oak-quantum ns=(-?\d+) limit=([1-8])\s*",line)
                            if oq and len(oak_quantum)<64:oak_quantum.append(tuple(map(int,oq.groups())))
                            oa=re.fullmatch(r"egold-oak-ack ns=(-?\d+) kind=([0-4]) count=(\d+)\s*",line)
                            if oa and len(oak_ack)<160:oak_ack.append(tuple(map(int,oa.groups())))
                            if line.startswith("egold-asc0-dsp"):
                                tx=re.fullmatch(r"egold-asc0-dsp ns=([0-9]{1,19}) kind=([0-7])\s*",line)
                                if not tx:raise ValueError("Unexpected ASC0 DSP event")
                                asc0_activity.setdefault(int(tx[2]),int(tx[1]))
''',1)
a='                report["native_literal_ram_scan"]='
assert s.count(a)==1
s=s.replace(a,'''                asc_names=("link_enabled","tx_seen","latched","pending_and_enabled",
                           "pending_read","acknowledged","enable_seen","tx_while_reset")
                asc_cutoff=origin+first_error if first_error is not None and origin is not None else None
                report["native_asc0_dsp"]={
                    "before_first_error_sample":None if asc_cutoff is None else [
                        name for i,name in enumerate(asc_names)
                        if i in asc0_activity and asc0_activity[i]<=asc_cutoff],
                    "all":[name for i,name in enumerate(asc_names) if i in asc0_activity]}
                def oak_irq_summary(rows):
                    return {"samples":len(rows),"armed_max":max((row[1] for row in rows),default=0),"blocked_line_checks_max":max((row[2] for row in rows),default=0)}
                irq_before=[row for row in oak_irq_delay if asc_cutoff is not None and row[0]<=asc_cutoff]
                report["native_oak_irq_write_delay"]={"candidate_enabled":os.environ.get("EGOLD_OAK_IRQ_WRITE_DELAY")=="1","before_first_error_sample":oak_irq_summary(irq_before),"all":oak_irq_summary(oak_irq_delay)}
                report["native_oak_quantum"]={"candidate_enabled":os.environ.get("EGOLD_OAK_SINGLE_STEP")=="1",
                    "before_first_error_sample":[row[1] for row in oak_quantum if asc_cutoff is not None and row[0]<=asc_cutoff],
                    "all":[row[1] for row in oak_quantum]}
                def oak_ack_summary(rows):
                    names=("read","request_field_nonzero_write","mcu_ack_field_nonzero_write","dsp_ack_field_nonzero_write","all_three_fields_zero_write")
                    return {"samples":len(rows),"lower_bounds":{names[k]:max((r[2] for r in rows if r[1]==k),default=0) for k in range(5)}}
                report["native_oak_ack"]={"enabled":os.environ.get("EGOLD_OAK_ACK_OBSERVE")=="1",
                    "before_first_error_sample":oak_ack_summary([r for r in oak_ack if asc_cutoff is not None and r[0]<=asc_cutoff]),
                    "all":oak_ack_summary(oak_ack)}
                def capcom_stopped_summary(rows):
                    out={}
                    names=("stopped_timer_writes","otherwise_matching_writes","delayed_matches")
                    for _,cat,n in rows:
                        key=names[cat]
                        out[key]=max(out.get(key,0),n)
                    return out
                cps_before=[row for row in capcom_stopped if first_error is not None and origin is not None and row[0]<=origin+first_error]
                report["native_capcom_stopped"]={"candidate_enabled":os.environ.get("EGOLD_CAPCOM_STOPPED_DELAY")=="1","before_first_error_sample_lower_bounds":capcom_stopped_summary(cps_before),"all_lower_bounds":capcom_stopped_summary(capcom_stopped)}
'''+a,1)
a='"native_dsp_public_service":report.get("native_dsp_public_service",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_capcom_stopped":report.get("native_capcom_stopped",{}),',1)

a='"native_capcom_stopped":report.get("native_capcom_stopped",{}),'
assert s.count(a)==1
s=s.replace(a,a+'\n        "native_asc0_dsp":report.get("native_asc0_dsp",{}),\n        "native_oak_irq_write_delay":report.get("native_oak_irq_write_delay",{}),\n        "native_oak_quantum":report.get("native_oak_quantum",{}),\n        "native_oak_ack":report.get("native_oak_ack",{}),',1)

compile(s,"measured_dsp_screen.py","exec")
p.with_name("measured_dsp_screen.py").write_text(s,encoding="utf-8")
