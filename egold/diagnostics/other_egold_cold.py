#!/usr/bin/env python3
"""Control experiment: unchanged public 16 MiB E-Gold dump on experimental PMB7850 board.
No identity recovery, no flash alteration, no physical/network use, no frame publication.
Board/LCD and flash-chip variants remain hypotheses for other phone models.
"""
import argparse,hashlib,json,os,pathlib,re,shutil,subprocess,tempfile,time
from collections import Counter
from mmio_diff import parse as parse_mmio, summary as summarize_mmio, summarize_model, summarize_provenance, summarize_transactions, summarize_xbus_ram, summarize_pcf8812
from c60_identity_boot import QMP,qtest,connect_tcp,port,rsp,keypad_path
def inspect_ppm_frame(w,h,pixels,root):
    """Payload-free geometry and allowlisted OCR of a real guest frame."""
    if len(pixels)!=w*h*3 or w<1 or h<1:return {"valid_frame":False}
    colors=Counter(pixels[i:i+3] for i in range(0,len(pixels),3))
    bg,count=colors.most_common(1)[0]
    points=[i//3 for i in range(0,len(pixels),3) if pixels[i:i+3]!=bg]
    result={"valid_frame":True,"sha256_rgb":hashlib.sha256(pixels).hexdigest(),
            "non_background_pixels":len(points),"total_pixels":w*h,
            "foreground_bbox":[min(p%w for p in points),min(p//w for p in points),
                               max(p%w for p in points),max(p//w for p in points)] if points else None}
    if not points:return result
    exe=shutil.which("tesseract") or str(pathlib.Path(os.environ.get("ProgramFiles","C:/Program Files"))/"Tesseract-OCR"/"tesseract.exe")
    if not pathlib.Path(exe).exists() and not shutil.which(exe):
        result["ocr_available"]=False;return result
    result["ocr_available"]=True
    # Inspect the actual foreground rectangle at multiple orientations. These
    # transforms are OCR-only; they do not modify the emulated LCD or firmware.
    x0,y0,x1,y1=result["foreground_bbox"]
    scale=8;pad=20;cw=x1-x0+1;ch=y1-y0+1
    ww=cw*scale+2*pad;hh=ch*scale+2*pad
    pgm=root/"frame-ocr.pgm"
    allowed={"SIEMENS","C55","MENU","SIM","PIN","WAIT","ERROR","NETWORK","PLEASE","INSERT","START","OK","WRONG","SOFTWARE"}
    matches=set();attempts=0;by_orientation={}
    try:
        for label,flip_x,flip_y in (("normal",False,False),("flip_x",True,False),
                                   ("flip_y",False,True),("rotate180",True,True)):
            raw=bytearray([255])*(ww*hh)
            for y in range(ch):
                yy=y1-y if flip_y else y0+y
                row=bytes([0 if pixels[(yy*w+(x1-x if flip_x else x0+x))*3:
                                       (yy*w+(x1-x if flip_x else x0+x))*3+3]!=bg else 255
                           for x in range(cw) for _ in range(scale)])
                for dy in range(scale):
                    start=(pad+y*scale+dy)*ww+pad
                    raw[start:start+len(row)]=row
            pgm.write_bytes(f"P5\n{ww} {hh}\n255\n".encode()+raw)
            recognized=set();ok=0
            for mode in ("6","7","11"):
                try:
                    proc=subprocess.run([exe,str(pgm),"stdout","--psm",mode],capture_output=True,timeout=8)
                    if proc.returncode==0:
                        attempts+=1;ok+=1
                        words=re.findall(r"[A-Z0-9]+",proc.stdout.decode("utf-8","ignore").upper())
                        recognized.update(w for w in words if w in allowed)
                except (OSError,subprocess.TimeoutExpired):continue
            matches.update(recognized)
            by_orientation[label]={"attempts":ok,"allowlisted_tokens":sorted(recognized)}
    finally:pgm.unlink(missing_ok=True)
    result["ocr_successful_attempts"]=attempts
    result["allowlisted_ocr_tokens"]=sorted(matches)
    result["ocr_orientations"]=by_orientation
    result["ocr_note"]="Allowlisted OCR guesses only; not proof of a recognizable menu."
    return result

def error_literal_counts(image):
    """Read-only literal candidates; packed resources are not excluded."""
    result={}
    for label,encoding in (("ascii","ascii"),("utf16le","utf-16le"),("utf16be","utf-16be")):
        result[label]={word:len(list(re.finditer(re.escape(word.encode(encoding)),image,re.I)))
                       for word in ("Wrong Software","Wrong","Software")}
    return result

def summarize_display_trace(lines):
    """Bounded executed-block order around real LCD aggregate markers.
    No instruction bytes, operand values, protected contents, or raw trace exported.
    """
    from collections import deque
    recent=deque(maxlen=48)
    rows=[];total=0;previous=0;matched=0;markers=0
    for line in lines:
        # QEMU CPU_LOG_EXEC: Trace 0: host_tb [cs_base/guest_pc/flags/cflags] ...
        m=re.search(r"\bTrace\s+\d+:\s+\S+\s+\[[0-9a-fA-F]+/([0-9a-fA-F]+)/",line)
        if m:
            total+=1;recent.append(int(m[1],16))
            continue
        m=re.search(r"\begold-pcf8812-aggregate bytes=(\d+) virtual_ns=(-?\d+)\b",line)
        if not m:continue
        count,ns=map(int,m.groups())
        if count<=previous:
            if count<previous:previous=0
            if count<=previous:continue
        previous=count;markers+=1
        if 450000000<=ns<=675000000 and total:
            matched+=1
            if len(rows)<32:
                # Code PCs only, not memory data or actual call-stack claims.
                order=list(recent)
                rows.append({"bytes":count,"virtual_ns":ns,"executed_tb_count":total,
                             "recent_unique_count":len(set(order)),
                             "last_tb_pc":hex(order[-1]) if order else None,
                             "recent_pc_order_digest":hashlib.sha256(",".join(map(str,order)).encode()).hexdigest()})
    return {"trace_entries":total,"lcd_markers":markers,"matched_markers":matched,
            "rows":rows,"rows_truncated":matched>len(rows),
            "note":"Nearest executed TB before LCD marker; temporal association only, not a call stack or resource cross-reference."}

def summarize_display_differential(lines):
    """Associate existing native LCD route events with bounded TB histories.
    No guest register, stack, memory, operand, instruction bytes, or raw log output.
    The ring contains TB-entry PCs, not 100000 retired instructions.
    """
    from collections import deque
    recent=deque(maxlen=100000)
    last_count=0;total=0;anchors={};marks={};route_pcs={0:Counter(),1:Counter()}
    # Existing public model event labels only, no MMIO addresses/values or
    # protected contents. Match timestamps in log order to TB ordinals.
    events=deque(maxlen=65536);event_dropped=0
    # Only the event-class sequence, not device address, value, or raw input.
    service_events=[];service_truncated=False;service_kinds={"XBUS_cpu_read","XBUS_cpu_write","mailbox_model_write","mailbox_model_read","mailbox_model_accept","mailbox_model_complete","mailbox_model_unsupported"}
    patterns=(
      ("NOR_program_setup",re.compile(r"egold-nor-program ns=(-?\d+) event=setup\b")),
      ("NOR_program_submit",re.compile(r"egold-nor-program ns=(-?\d+) event=submit\b")),
      ("NOR_program_complete",re.compile(r"egold-nor-program ns=(-?\d+) event=complete\b")),
      ("NOR_separate_region_read",re.compile(r"egold-protection-region-read region=[01] virtual_ns=(-?\d+)\b")),
      ("PMIC_access",re.compile(r"egold-pmic-access virtual_ns=(-?\d+)\b")),
      ("SSC_transfer",re.compile(r"egold-ssc-dispatch route=[0123] bits=\d+ virtual_ns=(-?\d+)\b")),
      ("XBUS_cpu_read",re.compile(r"egold-xbus-cpu ns=(\d+) off=[0-9a-fA-F]+ width=\d+ rw=R\b")),
      ("XBUS_cpu_write",re.compile(r"egold-xbus-cpu ns=(\d+) off=[0-9a-fA-F]+ width=\d+ rw=W\b")),
      ("mailbox_model_read",re.compile(r"egold-mbox-device ns=(\d+) event=read\b")),
      ("mailbox_model_write",re.compile(r"egold-mbox-device ns=(\d+) event=write\b")),
      ("mailbox_model_accept",re.compile(r"egold-mbox-device ns=(\d+) event=accept\b")),
      ("mailbox_model_complete",re.compile(r"egold-mbox-device ns=(\d+) event=complete\b")),
      ("mailbox_model_unsupported",re.compile(r"egold-mbox-device ns=(\d+) event=unsupported\b")),
      ("public_mmio_access",re.compile(r"egold-mmio ns=(\d+)\b")),
    )

    candidate_routes={0:0,1:0}
    for line in lines:
        m=re.search(r"\bTrace\s+\d+:\s+\S+\s+\[[0-9a-fA-F]+/([0-9a-fA-F]+)/",line)
        if m:
            pc=int(m[1],16)
            if pc<=0xffffff:
                recent.append(pc);total+=1
            continue
        for category,pattern in patterns:
            em=pattern.search(line)
            if not em:continue
            ns=int(em[1])
            if category in service_kinds:
                if len(service_events)<65536:service_events.append((total,category,ns))
                else:service_truncated=True
            if recent:
                if len(events)==events.maxlen:event_dropped+=1
                events.append((total,category,ns))
            break
        m=re.search(r"\begold-pcf8812-aggregate bytes=(\d+) virtual_ns=(-?\d+)\b",line)
        if m:
            last_count,ns=map(int,m.groups())
            if last_count in (102,816,918,1632):
                marks[str(last_count)]={"virtual_ns":ns,"trace_entries":total}
            continue
        m=re.search(r"\begold-pcf8812-route selected=1 command=0 reset=0 framed=[012] words=(\d+)\b",line)
        if not m or not recent or not (0<int(m[1])<=1024) or last_count>=1632:continue
        phase=0 if last_count<816 else 1
        candidate_routes[phase]+=1
        route_pcs[phase][recent[-1]]+=1
        if phase not in anchors:
            windows=[]
            for width in (512,2048,8192,32768,100000):
                n=min(width,len(recent));lo=total-n
                observed={}
                for ordinal,category,ns in events:
                    if not lo<ordinal<=total:continue
                    row=observed.setdefault(category,{"count":0,"first_ns":ns,"last_ns":ns})
                    row["count"]+=1
                    row["last_ns"]=ns
                windows.append({"requested_tb_entries":width,"retained_tb_entries":n,"categories":observed})
            anchors[phase]={"trace_entries":total,"history":list(recent),
                            "event_windows":windows,"event_ring_evictions":event_dropped}
    result={"ring_capacity_tb_entries":100000,"trace_entries":total,"raster_markers":marks,
            "selected_data_route_counts":[candidate_routes[0],candidate_routes[1]],
            "first_route_anchors":[]}
    for phase in (0,1):
        if phase not in anchors:continue
        h=anchors[phase]["history"]
        result["first_route_anchors"].append({"raster_candidate":phase+1,
          "trace_entries":anchors[phase]["trace_entries"],"retained_tb_entries":len(h),
          "unique_tb_count":len(set(h)),"nearest_tb_pc":hex(h[-1]),
          "existing_event_windows":anchors[phase]["event_windows"],
          "event_ring_evictions":anchors[phase]["event_ring_evictions"]})
    if len(anchors)==2:
        a,b=(anchors[i]["history"] for i in (0,1))
        suffix=0
        for x,y in zip(reversed(a),reversed(b)):
            if x!=y:break
            suffix+=1
        common=set(a)&set(b)
        result["anchor_comparison"]={"exact_common_suffix_tb_entries":suffix,
          "shared_unique_tb_count":len(common),"first_only_unique_tb_count":len(set(a)-common),
          "second_only_unique_tb_count":len(set(b)-common)}
        # Equal-length windows avoid mistaking a larger retained history for
        # a difference in code path. Only common display path landmarks are
        # emitted, never the private distinct branch history or operands.
        equal=[]
        for size in (128,512,2048,8192,32768):
            n=min(size,len(a),len(b))
            if not n:continue
            aa,bb=set(a[-n:]),set(b[-n:])
            equal.append({"tb_entries_each":n,"common_unique":len(aa&bb),
                          "first_only_unique":len(aa-bb),"second_only_unique":len(bb-aa)})
        result["equal_windows"]=equal
        # Does the XBUS/mailbox category sequence in the second renderer's
        # 8192-entry window occur earlier elsewhere? This tests recurrence,
        # not dependency or interpretation of data.
        end=anchors[1]["trace_entries"];lo=end-min(8192,len(b))
        selected=[(ordinal,kind,ns) for ordinal,kind,ns in service_events if lo<ordinal<=end]
        if 1<=len(selected)<=64:
            signature=tuple(kind for ordinal,kind,ns in selected)
            hits=[]
            for i in range(len(service_events)-len(signature)+1):
                if tuple(x[1] for x in service_events[i:i+len(signature)])==signature:
                    hits.append((service_events[i][2],service_events[i+len(signature)-1][2]))
            first_ns=selected[0][2];last_ns=selected[-1][2]
            before=[x for x in hits if x[1]<first_ns]
            after=[x for x in hits if x[0]>last_ns]
            result["second_route_service_recurrence"]={
              "signature_event_count":len(signature),"categories":dict(Counter(signature)),
              "first_ns":first_ns,"last_ns":last_ns,"prior_exact_sequence_matches":len(before),
              "later_exact_sequence_matches":len(after),"all_exact_sequence_matches":len(hits),
              "previous_match_end_ns":max((x[1] for x in before),default=None),
              "service_events_retained":len(service_events),"service_events_truncated":service_truncated,
              "note":"Category order only; ignores data, addresses, timing equality and intervening other event classes."}
        if suffix:
            result["common_transfer_landmark"]={"entry_tb_pc":hex(a[-suffix]),
                "end_tb_pc":hex(a[-1]),"consecutive_tb_entries":suffix,
                "both_have_predecessor":len(a)>suffix and len(b)>suffix,
                "predecessors_differ":len(a)>suffix and len(b)>suffix and a[-suffix-1]!=b[-suffix-1]}
        # Find the closest common 8-entry context *before* the terminal
        # identical transfer run. Recurrence can be a polling loop or IRQ,
        # so even an exact earlier match is not a call-stack reconstruction.
        n=min(4096,len(a)-suffix,len(b)-suffix)
        if n>=8:
            x=a[len(a)-suffix-n:len(a)-suffix]
            y=b[len(b)-suffix-n:len(b)-suffix]
            prior={}
            for i in range(n-7):prior[tuple(x[i:i+8])]=i
            candidates=[]
            for j in range(n-7):
                key=tuple(y[j:j+8])
                if key in prior:
                    i=prior[key]
                    candidates.append((max(n-i-8,n-j-8), (n-i-8)+(n-j-8), i,j))
            if candidates:
                _,_,i,j=min(candidates)
                result["prior_common_landmark"]={"common_tb_entries":8,"entry_tb_pc":hex(x[i]),
                   "end_tb_pc":hex(x[i+7]),"first_gap_tb_entries":n-i-8,
                   "second_gap_tb_entries":n-j-8,"candidate_matches":len(candidates),
                   "window_tb_entries_each":n}
        shared=set(route_pcs[0])&set(route_pcs[1])
        common_routes=sorted(shared,key=lambda p:(-min(route_pcs[0][p],route_pcs[1][p]),p))[:8]
        result["shared_route_predecessors"]=[{"tb_pc":hex(p),"first_count":route_pcs[0][p],"second_count":route_pcs[1][p]} for p in common_routes]
    result["note"]="Route marker is model transfer, not a retired call; nearest TB is a temporal association. First data route after 816 is a candidate onset, not guaranteed first accepted text pixel."
    return result

def summarize_display_memory_map(text,check_high_window=False,private_low_ranges=None):
    """Classify the three known display TBs and optionally check full CFI coverage.
    No memory contents, register state, raw map, or unrelated ranges exported.
    """
    pcs=(0x91aa50,0x91aa68,0x91aac4)
    rows=[];memory_view=False;in_memory=False;linear=[]
    low=[];low_examples=[];low_pcs=(0x2869c,0x286a0)
    for line in text.splitlines():
        if line.startswith("FlatView #"):in_memory=False
        if re.match(r'\s*AS "memory",',line):
            in_memory=True;memory_view=True
        if not in_memory:continue
        m=re.fullmatch(r"\s*([0-9a-fA-F]+)-([0-9a-fA-F]+) \(prio -?\d+, ([a-z/-]+)\): ([^@]+?)(?: @([0-9a-fA-F]+))?\s*",line)
        if not m:continue
        start,end=int(m[1],16),int(m[2],16)
        offset=int(m[5],16) if m[5] else 0
        cfi=m[4].strip().startswith("cfi-flash[")
        if check_high_window and 0<=start<0x800000 and end>=start:
            # Low-window topology only. Do not read any code or memory data.
            stop=min(end+1,0x800000)
            ordinary=cfi and m[3] in ("romd","nv-romd","rom","nv-rom")
            low.append((start,stop,cfi,cfi and offset==start,ordinary))
            if cfi:
                category="cfi_linear" if offset==start else "cfi_other"
            elif m[3] in ("ram","ramd","nv-ram","nv-ramd"):
                category="ram"
            elif m[3] in ("rom","romd","nv-rom","nv-romd"):
                category="rom"
            elif m[3]=="i/o":
                category="io"
            else:category="other"
            if private_low_ranges is not None:
                private_low_ranges.append((start,stop,category))

            for pc in low_pcs:
                if start<=pc<stop:
                    low_examples.append({"already_observed_pc":hex(pc),"cfi_mapping":cfi,
                        "low_linear_consistent":cfi and pc-start+offset==pc,
                        "ordinary_cfi_romd":ordinary,"region_class":category})
        if check_high_window and cfi and offset==start-0x800000 and start<0x1000000:
            linear.append((start,min(end+1,0x1000000)))
        for pc in pcs:
            if not start<=pc<=end:continue
            rows.append({"known_display_tb_pc":hex(pc),"ordinary_cfi_romd":cfi and m[3] in ("romd","nv-romd","rom","nv-rom"),
                         "high_8m_linear_consistent":cfi and pc-start+offset==pc-0x800000})
    result={"memory_flatview_found":memory_view,"known_display_pc_count":len(pcs),
            "matches":rows[:len(pcs)*2],"ambiguous":len(rows)!=len(pcs) or len({r["known_display_tb_pc"] for r in rows})!=len(pcs)}
    if check_high_window:
        cursor=0x800000
        for lo,hi in sorted(linear):
            if lo!=cursor:
                cursor=-1
                break
            cursor=hi
        result["full_linear"]=not result["ambiguous"] and cursor==0x1000000
        # No low region names or addresses beyond two pre-observed PCs.
        overlap=False;prev=0
        for lo,hi,*_ in sorted(low):
            if lo<prev:overlap=True
            prev=max(prev,hi)
        result["low_topology"]={"valid":memory_view and not overlap and bool(low),
            "mapped_bytes":sum(hi-lo for lo,hi,*_ in low) if not overlap else None,
            "cfi_bytes":sum(hi-lo for lo,hi,cfi,_,_ in low if cfi) if not overlap else None,
            "linear_cfi_bytes":sum(hi-lo for lo,hi,_,linearity,_ in low if linearity) if not overlap else None,
            "ordinary_cfi_bytes":sum(hi-lo for lo,hi,_,_,ordinary in low if ordinary) if not overlap else None,
            "known_low_pc_matches":low_examples[:4],"known_low_pc_unambiguous":len(low_examples)==2 and len({x["already_observed_pc"] for x in low_examples})==2}

    return result

def public_screen_acceptance(report):
    """Only screen observation, known diagnostic CC7 and exact image guard.
    Never serialize arbitrary generic report fields or screenshot pixels.
    """
    from lcd_call_trace import FW24, ERROR_RGB
    frames=[]
    for group in ("early_frame_samples","frames","late_screen_samples"):
        frames.extend(report.get(group,[]))
    for group in ("independent_frame","final_frame"):
        if isinstance(report.get(group),dict):frames.append(report[group])
    rows=[]
    allowed={"SIEMENS","C55","MENU","SIM","PIN","WAIT","ERROR","NETWORK","PLEASE","INSERT","START","OK","WRONG","SOFTWARE"}
    for row in frames[:64]:
        ins=row.get("frame_inspection",{})
        digest=ins.get("sha256_rgb")
        d= digest if isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) else None
        rows.append({"trigger":row.get("trigger"),"before_capture_ns":row.get("before_capture_ns"),
          "after_capture_ns":row.get("after_capture_ns"),"size":row.get("size"),
          "colors":row.get("colors"),"available":not row.get("frame_unavailable",False) and "size" in row,
          "rgb_sha256":d,"known_wrong_software_rgb":d==ERROR_RGB,
          "ocr_tokens":sorted(set(ins.get("allowlisted_ocr_tokens",[]))&allowed)})
    codes=[]
    for row in report.get("live_cc7_sequence",[]):
        m=re.fullmatch(r"OK 0x([0-9a-fA-F]{1,8})",str(row.get("cc7","")))
        if m and int(m[1],16)<=0xffff:codes.append(f"{int(m[1],16):04X}")
    natural=report.get("process_exit_before_cleanup")
    return {"unchanged_image":report.get("unchanged_image") is True and report.get("sha256")==FW24,
        "frame_samples":rows,"public_cc7_codes":codes,
        "known_error_frame_seen":any(x["known_wrong_software_rgb"] for x in rows),
        "native_display_accepted_bytes":report.get("pcf8812_ddram",{}).get("accepted_bytes_observed"),
        "process_exited":natural is not None,"exit_code":natural,
        "observation_host_error":bool(report.get("host_stderr_categories")) or natural not in (None,0)}


def trial(binary,board,flash,chip,model,extended=False,psram_mib=2,io_trace=True,p6_pulls=0,status_break=False,gpio_i2c=False,p8_14_high=False,poll_status_live=False,secsi_alias=False,p7_10_low=False,p7_12_high=False,p7_13_high=False,c55_bus_break=False,c55_sram_cs2=False,narrow_cc7_trace=False,c55_peripheral_trace=False,c55_pcl_gate=False,vcpu_timers=False,live_frame_summary=False,capcom2_live_mode=False,virtual_key_hold=False,capcom2_itc_trace=False,capcom2_start_reload=False,hardware_aggregate=False,mmio_diff=False,b102_path=False,builtin_b102_path=False,ssc_half_duplex_tx=False,inspect_frame=False,capture_dir=None,tcg_cache_mib=0,host_timeout=30,native_i2c=False,native_flash=False,j3a_timing_reference=False,display_origin=False,lcd_calls=False,lcd_ram_control=False,lcd_nor_categories=False,screen_acceptance=False):
    if capture_dir and os.environ.get("GITHUB_ACTIONS")=="true":raise ValueError("raw frame capture is local only")
    if capture_dir:capture_dir.mkdir(parents=True,exist_ok=True)
    original=flash.read_bytes()
    if lcd_calls or screen_acceptance:
        import lcd_call_trace as lcd
        lcd.verify_image(original)
        if lcd_calls and (chip != "intel-j3" or not model.startswith("C55 FW24") or
                not (vcpu_timers and virtual_key_hold and live_frame_summary and poll_status_live) or
                any((display_origin, mmio_diff, b102_path, builtin_b102_path, status_break,
                     c55_bus_break, c55_peripheral_trace, capcom2_live_mode, capture_dir, inspect_frame))):
            raise ValueError("LCD caller mode requires the exclusive C55 observation profile")
        if screen_acceptance and (chip!="intel-j3" or not model.startswith("C55 FW24") or
            not (vcpu_timers and virtual_key_hold and live_frame_summary and poll_status_live and inspect_frame) or
            any((lcd_calls,display_origin,mmio_diff,b102_path,builtin_b102_path,status_break,c55_bus_break,c55_peripheral_trace,capcom2_live_mode,capture_dir))):
            raise ValueError("screen acceptance requires exclusive unchanged C55 profile")
    report={"model":model,"offline_only":True,"j3a_timing_reference":j3a_timing_reference,"host_tcg_cache_mib":tcg_cache_mib,"host_timeout_s":host_timeout,"native_i2c_profile":native_i2c,"native_flash_profile":native_flash,"vcpu_timers":vcpu_timers,"capcom2_start_reload_hypothesis":capcom2_start_reload,"ssc_half_duplex_tx_hypothesis":ssc_half_duplex_tx,"unchanged_image":True,"bytes":len(original),
            "sha256":hashlib.sha256(original).hexdigest(),"chip_hypothesis":chip,
            "board_hypothesis":"C60 PMB7850 Epson profile; not verified for this model","psram_mib":psram_mib,"io_trace":io_trace,"p6_pull_mask":p6_pulls,"gpio_i2c":gpio_i2c,"p8_14_high_hypothesis":p8_14_high,"secsi_alias_hypothesis":secsi_alias,"p7_10_low_hypothesis":p7_10_low,"p7_12_high_hypothesis":p7_12_high,"p7_13_high_hypothesis":p7_13_high,"c55_bus_break":c55_bus_break,"c55_sram_cs2_hypothesis":c55_sram_cs2,"narrow_cc7_trace":narrow_cc7_trace,"c55_peripheral_trace":c55_peripheral_trace,"c55_pcl_gate_hypothesis":c55_pcl_gate,"frames":[]}
    if display_origin:report["error_literal_candidates"]=error_literal_counts(original)
    if len(original)!=(0x800000 if chip=="intel-j3" else 0x1000000):
        report["reason"]="not_complete_for_selected_flash_geometry";return report
    report["reset_vector_far_jump"]=original[0x7fffc]==0xfa
    if not report["reset_vector_far_jump"]:
        report["reason"]="original_reset_vector_missing_or_other_layout";return report
    props="vid = 0x0001, pid = 0x227e, pid2 = 0x2212, pid3 = 0x2200, c166-byte-writes = true" if chip=="amd" else "vid = 0x0089, pid = 0x0017" if chip=="intel-j3" else "vid = 0x0089, pid = 0x8856"
    if j3a_timing_reference:
        if chip!="intel-j3" or not native_flash:raise ValueError("J3A timing reference is native Intel J3A only")
        # Intel 290667-011 Table 18 typical full buffer 218us vs
        # CFI Table 25 128us. Existing device property is per-mille;
        # this controlled profile scales ALL operation durations and
        # retains inherited partial-buffer scaling. No CFI/OTP/data changes.
        props+=", time-min = 1703, time-max = 1703"
    if native_flash and chip=="amd":props=props.replace(", c166-byte-writes = true","")
    if secsi_alias:
        if native_flash:raise ValueError("Legacy read-alias hypothesis is not part of native flash")
        if chip!="amd":raise ValueError("SecSi read alias is AMD-only")
        props+=", c166-secsi-read-alias = true"
    with tempfile.TemporaryDirectory() as d:
        root=pathlib.Path(d);cfg=root/"board.toml";debug=root/"private.log"
        pending_frame_inspections=[]
        private_low_maps=[]
        config=board.read_text(encoding="utf-8")
        if psram_mib==0.5:
            assert config.count("size = 0x200000")==1
            assert config.count('"A[0..19]" = "A[1..20]"')==1
            config=config.replace("size = 0x200000","size = 0x80000").replace('"A[0..19]" = "A[1..20]"','"A[0..17]" = "A[1..18]"')
        if psram_mib==1:
            assert config.count("size = 0x200000")==1
            assert config.count('"A[0..19]" = "A[1..20]"')==1
            config=config.replace("size = 0x200000","size = 0x100000").replace('"A[0..19]" = "A[1..20]"','"A[0..18]" = "A[1..19]"')
        if c55_sram_cs2:
            # Exact C55 FW24 hardware observation: BUSCON1 inactive,
            # BUSCON2=05ae active, ADDRSEL2=0009 (low 2 MiB window).
            # The 512 KiB SRAM is an independent C55 board hypothesis;
            # leave flash on CS0 and do not alter guest code or registers.
            if chip!="intel-j3" or psram_mib!=0.5:
                raise ValueError("CS2 SRAM trial is for C55 8 MiB/512 KiB only")
            assert config.count('CS1 = "CS_SRAM"')==1 and 'CS2 =' not in config
            config=config.replace('CS1 = "CS_SRAM"','CS2 = "CS_SRAM"',1)
        if "pcf8812" in config:
            report["board_hypothesis"]="C60-derived experimental PCF8812 panel fixture; C55 wiring unverified"
            report["rs_p76_hypothesis"]='P7_6 = "LCD_RS"' in config
        # Independent M55 board-input hypotheses. Default C60 profile remains unchanged.
        if p7_10_low:
            assert config.count("P7_10 = 1")==1
            config=config.replace("P7_10 = 1","P7_10 = 0",1)
        if p7_12_high:
            assert config.count("P7_12 = 0")==1
            config=config.replace("P7_12 = 0","P7_12 = 1",1)
        if p7_13_high:
            assert "[gpio.inputs]" in config and "P7_13 =" not in config
            config=config.replace("[gpio.inputs]","[gpio.inputs]\nP7_13 = 1",1)
        if p8_14_high:
            # Experimental MC60 board-identification input only; C60 default
            # remains low. Native 0362 follows original P8 read at 9DA120.
            assert config.count("P8_14 = 0")==1
            config=config.replace("P8_14 = 0","P8_14 = 1",1)
        if p6_pulls:
            # MC60 schematic shows 3.3k pull-ups on the I2C lines, but the
            # correspondence to P6.12/P6.13 is an experimental hypothesis
            # suggested by observed input release and repeated direction changes.
            assert "[gpio.inputs]" in config
            extra="\n"+("P6_12 = 1\n" if p6_pulls&1 else "")+("P6_13 = 1\n" if p6_pulls&2 else "")
            config=config.replace("[gpio.inputs]","[gpio.inputs]"+extra,1)
        flash_pins='"A[0..21]" = "A[1..22]"' if chip=="intel-j3" else '"A[0..22]" = "A[1..23]"'
        if c55_pcl_gate:
            if not c55_sram_cs2 or chip!="intel-j3":
                raise ValueError("PCL gate experiment uses the C55 CS2/J3 board only")
            assert config.count("[gpio.aliases]")==1
            config=config.replace("[gpio.aliases]",'[gpio.aliases]\nPCL_CS0_WRITE_ALLOWED = "FLASH_WRITE_ALLOWED"',1)
            props+=", pcl-write-gate = true"
            flash_pins+=', PCL_WRITE_ALLOWED = "FLASH_WRITE_ALLOWED"'
        cfg.write_text(config+"""
[peripheral.FLASH0]
type = "cfi-flash"
props = {"""+props+"""}
pins = { CE = "CS_FLASH_1", OE = "RD", WE = "WR", """+flash_pins+""", "DQ[0..15]" = "D[0..15]" }
""",encoding="utf-8")
        ps=set()
        while len(ps)<3:ps.add(port())
        qp,tp,gp=ps
        cmd=[str(binary.resolve()),"-M","generic-board,board="+str(cfg)+",fullflash=flash",
             "-blockdev","driver=raw,node-name=flash,read-only=on,file.driver=file,file.filename="+str(flash.resolve()),
             "-display","none","-serial","none","-monitor","none","-S","-nic","none",
             "-qmp",f"tcp:127.0.0.1:{qp},server=on,wait=off","-qtest",f"tcp:127.0.0.1:{tp},server=on,wait=off",
             "-gdb",f"tcp:127.0.0.1:{gp}","-qtest-log","NUL","-accel","tcg,thread=single","-icount","shift=7,align=off,sleep=off",
             "-global","pmb7850-cgu.ssc-clock-multiplier=2","-global","pmb7850-cgu.ssc-field2-divisor=2",
             "-d","int,guest_errors,unimp","-D",str(debug),"-debug-channels",("log=d0950,s1d15g14,pmb7850-twi,cfi-flash,io=ifx16-module,c166-unknown,time=on" if io_trace else "log=d0950,s1d15g14,pmb7850-twi,cfi-flash,time=on")]
        if vcpu_timers:
            accel=cmd.index("-accel")
            cmd[accel+1]="tcg,thread=single,vcpu-timers=on"
            icount=cmd.index("-icount");del cmd[icount:icount+2]
        if tcg_cache_mib:
            cmd[cmd.index("-accel")+1]+=f",tb-size={tcg_cache_mib}"
        if narrow_cc7_trace:
            # Keep virtual execution fast; instrument the CAPCOM1 public
            # register device only. Full private trace is never published.
            cmd[-1]="log=d0950,s1d15g14,pcf8812,pmb7850-twi,cfi-flash,io=pmb7850-capcom1,time=on"
        if c55_peripheral_trace:
            # Omit high-volume Boot ROM GPIO/ITC polling. Only actual
            # peripheral public addresses are parsed; no guest data.
            cmd[-1]="log=d0950,s1d15g14,pcf8812,pmb7850-twi,cfi-flash,io=c166-unknown,pmb7850-capcom1,pmb7850-tpu,pmb7850-twi,pmb7850-rtc,pmb7850-ssc,time=on"
        if (hardware_aggregate or mmio_diff) and c55_peripheral_trace:
            cmd[-1]=cmd[-1].replace("log=d0950,","log=pmb7850-mailbox,d0950,").replace("io=c166-unknown,","io=pmb7850-mailbox,c166-unknown,")
        if capcom2_itc_trace and c55_peripheral_trace:
            cmd[-1]=cmd[-1].replace("time=on","c166-itc,time=on")
        if c55_pcl_gate and c55_peripheral_trace:
            cmd[-1]=cmd[-1].replace("time=on","pmb7850-pcl,time=on")
        if native_i2c:
            cmd[-1]=cmd[-1].replace("pmb7850-twi","pmb7850-i2c")
        elif gpio_i2c:cmd+=["-global","pmb7850-port.p6-i2c=true"]
        if capcom2_start_reload:cmd+=["-global","pmb7850-capcom1.capcom2-reload-on-first-start=on"]
        if lcd_calls or screen_acceptance:
            # No device debug channels, MMIO values, disassembly or CPU dump.
            channel=cmd.index("-debug-channels")
            del cmd[channel:channel+2]
            cmd[cmd.index("-d")+1]="int,guest_errors"
        env=os.environ.copy()
        env.pop('EGOLD_MMIO_TRACE',None)
        env.pop('EGOLD_XRAM_CPU_TRACE',None)
        env.pop('EGOLD_B102_PATH',None)
        env.pop('EGOLD_SSC_HALF_DUPLEX_TX',None)
        env.pop("EGOLD_DISPLAY_CONTROL_KIND",None)
        if lcd_calls and lcd_ram_control:env["EGOLD_DISPLAY_CONTROL_KIND"]="1"
        env.pop("EGOLD_DISPLAY_NOR_CATEGORIES",None)
        if lcd_calls and lcd_ram_control and lcd_nor_categories:env["EGOLD_DISPLAY_NOR_CATEGORIES"]="1"
        if ssc_half_duplex_tx:env['EGOLD_SSC_HALF_DUPLEX_TX']='1'
        if mmio_diff:
            env['EGOLD_MMIO_TRACE']='1'
            if vcpu_timers:
                env['EGOLD_XRAM_CPU_TRACE']='1'
                if b102_path:env['EGOLD_B102_PATH']='1'
        report['b102_path_enabled']=bool(b102_path and mmio_diff and vcpu_timers)
        report['builtin_b102_path_enabled']=bool(builtin_b102_path)
        stderr=root/'private-stderr.log'
        with stderr.open('wb') as sink:
            p=subprocess.Popen(cmd,cwd=binary.resolve().parent,stdout=subprocess.DEVNULL,stderr=sink,env=env)
        try:
            with connect_tcp(qp,p) as qs,connect_tcp(tp,p) as ts,connect_tcp(gp,p) as gs:
                q=QMP(qs);t=qtest(ts)
                key=keypad_path(q)
                q.call("qom-set",{"path":key,"property":"power-key","value":True})
                if c55_bus_break:
                    # Hardware-only breakpoint immediately before the observed
                    # C55 FW24 BUSCON2 write at PC 0x1286c. No guest bytes or
                    # packet/identity data are read, no register is forced.
                    if chip!="intel-j3" or len(original)!=0x800000:
                        raise ValueError("This diagnostic is specific to the unchanged 8 MiB C55 profile")
                    gs.settimeout(25)
                    site=0x1286c
                    assert rsp(gs,f"Z0,{site:x},2")=="OK"
                    stop=rsp(gs,"c")
                    pc=int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")
                    # Public EBU, PORT4, GPT, CC7 only.
                    addresses=(0xff0c,0xff12,0xff14,0xff16,0xff18,0xff1a,
                               0xfe18,0xfe1a,0xfe1c,0xfe1e,0xffc8,0xffca,
                               0xfe42,0xff42,0xfe44,0xff44,0xfe8e)
                    def hw():
                        return {hex(a):t(f"readw 0x{a:x}") for a in addresses}
                    result=report["c55_ebu_observation"]={"observed_pc":hex(pc),"reached":pc==site,"stop_kind":stop[:1]}
                    if pc==site:
                        result["before"]=hw()
                        assert rsp(gs,f"z0,{site:x},2")=="OK"
                        rsp(gs,"s")
                        result["after_pc"]=hex(int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little"))
                        result["after"]=hw()
                    q.call("quit")
                    return report
                if poll_status_live:
                    # Keep guest running. Only read the public diagnostic CC7
                    # register; no debugger breakpoints or arbitrary RAM.
                    rsp(gs,"D")
                    def guest_clock():
                        m=re.search(r"C166DIAG[^\n]*virtual_ns=(-?\d+)",q.hmp("info registers"))
                        if not m:raise RuntimeError("guest clock observation unavailable")
                        return int(m.group(1))
                    hold_start=guest_clock() if virtual_key_hold else None
                    q.call("cont");started=time.monotonic();next_clock_check=started
                    prior=None;released=False;rows=report.setdefault("live_cc7_sequence",[])
                    builtin_active=False;next_builtin_check=started
                    display_active=False;display_done=False;next_display_check=started
                    modes=report.setdefault("capcom2_mode_samples",[]);previous_mode=None
                    timer_samples=report.setdefault("capcom2_reload_samples",[]);previous_reload=None
                    def sample_live_frame(status,trigger):
                        frame=root/"screen.ppm"
                        row={"cc7":status,"trigger":trigger}
                        try:
                            q.call("screendump",{"filename":str(frame),"format":"ppm"})
                            hdr=frame.read_bytes().split(b"\n",3)
                            w,h=map(int,hdr[1].split())
                            row["size"]=[w,h];row["colors"]=len(set(hdr[3][i:i+3] for i in range(0,len(hdr[3]),3)))
                            if lcd_calls:
                                row["reference_match"]=hashlib.sha256(hdr[3]).hexdigest()==lcd.ERROR_RGB
                            if row["colors"]>1:
                                if inspect_frame:pending_frame_inspections.append((row,w,h,hdr[3]))
                                if capture_dir:
                                    name=f"frame-{len(report['frames']):02d}-{trigger}.ppm"
                                    (capture_dir/name).write_bytes(frame.read_bytes())

                        except Exception:row["frame_unavailable"]=True
                        finally:frame.unlink(missing_ok=True)
                        return row
                    while time.monotonic()-started<(host_timeout if virtual_key_hold else 12):
                        status=None if lcd_calls else t("readw 0xfe8e")
                        if capcom2_live_mode and len(modes)<64:
                            def public_word(a):return int(t(f"readw 0x{a:x}").split()[1],16)
                            con=public_word(0xff20);ccm=public_word(0xff24);ic=public_word(0xf16c);ic55=public_word(0xf16e)
                            fields={"t7_run":bool(con&0x40),"t7_counter":bool(con&8),"t7_divider":con&7,
                                    "t8_run":bool(con&0x4000),"t8_counter":bool(con&0x800),"t8_divider":(con>>8)&7,
                                    "cc22_mode":(ccm>>8)&7,"cc22_timer":(ccm>>11)&1,
                                    "ic54_enabled":bool(ic&0x40),"ic54_pending":bool(ic&0x80),"ic54_level":(ic>>2)&15,
                                    "ic55_enabled":bool(ic55&0x40),"ic55_pending":bool(ic55&0x80),"ic55_level":(ic55>>2)&15}
                            if fields!=previous_mode:
                                modes.append({"wall_s":round(time.monotonic()-started,4),**fields});previous_mode=fields
                                t8=public_word(0xf052);rel=public_word(0xf056)
                                # Public timing relation only: no register payload is published.
                                timer_samples.append({"wall_s":round(time.monotonic()-started,4),"running":fields["t8_run"],"reload_is_zero":rel==0,"reload_near_wrap":rel>=0xf000,"reload_minus_counter":rel-t8,"remaining_to_overflow":0x10000-t8})
                        if status!=prior:
                            rows.append({"wall_s":round(time.monotonic()-started,4),"cc7":status})
                            prior=status
                            if live_frame_summary and len(report["frames"])<12:
                                report["frames"].append(sample_live_frame(status,"cc7_change"))
                        now=time.monotonic()
                        if virtual_key_hold and (screen_acceptance or not released or (live_frame_summary and "independent_frame" not in report)) and now>=next_clock_check:
                            next_clock_check=now+.02
                            stamp=guest_clock()
                            elapsed=stamp-hold_start
                            if not released and elapsed>=700000000:
                                q.call("qom-set",{"path":key,"property":"power-key","value":False})
                                report["power_key_release_virtual_ns"]=elapsed;released=True
                            if live_frame_summary and model.startswith("C55 FW24") and "independent_frame" not in report:
                                early=report.setdefault("early_frame_samples",[])
                                targets=(495000000,540000000,575000000,650000000,850000000,1250000000)
                                ready=[target for target in targets if elapsed>=target and
                                       (not early or target>early[-1]["requested_ns"])]
                                # Never start a pre-release screenshot close to the power-key deadline.
                                if ready and len(early)<6 and (released or elapsed<675000000):
                                    target=max(ready)
                                    row=sample_live_frame(status,f"virtual_{target//1000000}ms")
                                    row["requested_ns"]=target
                                    row["before_capture_ns"]=elapsed
                                    row["after_capture_ns"]=guest_clock()-hold_start
                                    if (display_origin or lcd_calls) and target in (495000000,540000000):
                                        # HMP reports mapping topology, not bytes. Keep only fixed PC classifications.
                                        private_snapshot=[]
                                        row["display_memory_topology"]=summarize_display_memory_map(q.hmp("info mtree -f"),check_high_window=lcd_calls,private_low_ranges=private_snapshot)
                                        if lcd_calls and row["display_memory_topology"]["low_topology"]["valid"]:
                                            private_low_maps.append(private_snapshot)
                                        row["topology_observed_after_ns"]=guest_clock()-hold_start
                                        if lcd_calls:
                                            topology=row["display_memory_topology"]
                                            row["full_linear"]=topology["full_linear"]
                                            row["known_mapping"]=not topology["ambiguous"] and all(
                                                m["high_8m_linear_consistent"] for m in topology["matches"])
                                            row["known_romd"]=row["known_mapping"] and all(
                                                m["ordinary_cfi_romd"] for m in topology["matches"])
                                    early.append(row)
                                    if lcd_calls and released and target>=850000000:break
                            if live_frame_summary and released and "independent_frame" not in report and elapsed>=1500000000:
                                report["independent_frame"]=sample_live_frame(status,"virtual_1p5s")
                                report["independent_frame"]["virtual_ns"]=elapsed
                            if screen_acceptance and released:
                                late=report.setdefault("late_screen_samples",[])
                                ready=[x for x in (2500000000,5000000000,8000000000) if elapsed>=x and (not late or x>late[-1]["requested_ns"])]
                                if ready:
                                    target=max(ready);row=sample_live_frame(status,f"virtual_{target//1000000}ms")
                                    row["requested_ns"]=target;row["before_capture_ns"]=elapsed
                                    row["after_capture_ns"]=guest_clock()-hold_start
                                    late.append(row)
                                    if target>=8000000000:break
                        elif not released and not virtual_key_hold and now-started>=.7:
                            q.call("qom-set",{"path":key,"property":"power-key","value":False})
                            released=True
                        if lcd_calls and not display_done and now>=next_display_check:
                            next_display_check=now+.005
                            stamp=guest_clock()
                            if not display_active and 454000000<=stamp<469000000:
                                lcd.set_observation(q,True)
                                report["display_trace_start_ns"]=stamp
                                display_active=True
                            limited=debug.stat().st_size>128*1024*1024
                            if display_active and (stamp>=605000000 or limited):
                                lcd.set_observation(q,False)
                                report["display_trace_stop_ns"]=stamp
                                report["display_trace_size_limit"]=limited
                                display_active=False;display_done=True
                        if display_origin and not display_done and now>=next_display_check:
                            next_display_check=now+.005
                            stamp=guest_clock()
                            if not display_active and 450000000<=stamp<530000000:
                                q.hmp("log int,guest_errors,unimp,exec,nochain")
                                report["display_trace_start_ns"]=stamp
                                display_active=True
                            if display_active and (stamp>=675000000 or debug.stat().st_size>128*1024*1024):
                                q.hmp("log int,guest_errors,unimp")
                                report["display_trace_stop_ns"]=stamp
                                report["display_trace_size_limit"]=debug.stat().st_size>128*1024*1024
                                display_active=False;display_done=True
                        if builtin_b102_path and not builtin_active and now>=next_builtin_check:
                            next_builtin_check=now+.015
                            if released:
                                stamp=guest_clock()
                                if stamp>=2550000000:
                                    # The public QEMU HMP log command changes only logging.
                                    # Keep existing categories and add complete TB-entry logging.
                                    q.hmp("log int,guest_errors,unimp,exec,nochain")
                                    builtin_active=True
                                    report["builtin_trace_started_virtual_ns"]=stamp
                        if builtin_active and status.strip().lower().endswith("b102"):
                            q.hmp("log int,guest_errors,unimp")
                            report["builtin_trace_stopped_on_b102"]=True
                            builtin_active=False
                            builtin_b102_path=False
                        if len(rows)>=64:break
                        time.sleep(.003)
                    if live_frame_summary:
                        report["final_frame"]=sample_live_frame(status,"end_of_poll")
                        if virtual_key_hold:
                            report.setdefault("independent_frame",{"trigger":"virtual_1p5s","frame_unavailable":True,"reason":"virtual_threshold_not_observed"})
                    q.call("quit")
                    return report
                if status_break:
                    # Previously observed original FW10 writes to the public
                    # hardware CC7 diagnostic register, not a guest code/data dump.
                    gs.settimeout(20)
                    sites=(0x9d95d4,0x9b5582)
                    for site in sites:assert rsp(gs,f"Z0,{site:x},2")=="OK"
                    stop=rsp(gs,"c")
                    pc=int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little")
                    if pc in sites:
                        row={"pc":hex(pc),"prior_status":t("readw 0xfe8e"),
                             "stop_kind":stop[:1]}
                        assert rsp(gs,f"z0,{pc:x},2")=="OK"
                        rsp(gs,"s")
                        row["result_status"]=t("readw 0xfe8e")
                        row["next_pc"]=hex(int.from_bytes(bytes.fromhex(rsp(gs,"p10")),"little"))
                        report["original_status_write"]=row
                    q.call("quit")
                    return report
                rsp(gs,"D");q.call("cont");elapsed=0;released=False
                for delay in ((.05,.05,.1,.1,.2,.3,.5,1,2,4,8,16,24,32) if extended else (.05,.05,.1,.1,.2,.3,.5,1,2)):
                    time.sleep(delay);elapsed+=delay
                    status=q.call("query-status");q.call("stop")
                    if elapsed>=.7 and not released:
                        q.call("qom-set",{"path":key,"property":"power-key","value":False});released=True
                    regs=q.hmp("info registers")
                    pc=re.search(r"\bPC=([0-9a-f]+)",regs,re.I)
                    row={"wall_s":round(elapsed,3),"pc":hex(int(pc.group(1),16)) if pc else None,"cc7":t("readw 0xfe8e"),"status":status.get("status")}
                    ds=re.search(r"C166DIAG power=(\d+) halted=(\d+) pending=(\d+) level=(\d+) vector=(\d+) pec=(\d+) hard=(\d+) exit=(\d+) virtual_ns=(-?\d+)",regs)
                    if ds:row["cpu_status"]=dict(zip(("power","halted","pending","level","vector","pec","hard","exit","virtual_ns"),map(int,ds.groups())))
                    row["hw_status"]={hex(a):t(f"readw 0x{a:x}") for a in (0xffb2,0xff9a,0xffc8,0xef3a,0xef3e,0xf1b2,0xe034)}
                    frame=root/"screen.ppm"
                    try:
                        q.call("screendump",{"filename":str(frame),"format":"ppm"})
                        hdr=frame.read_bytes().split(b"\n",3);w,h=map(int,hdr[1].split())
                        row["size"]=[w,h];row["colors"]=len(set(hdr[3][i:i+3] for i in range(0,len(hdr[3]),3)))
                    except Exception:row["frame_unavailable"]=True
                    finally:frame.unlink(missing_ok=True)
                    report["frames"].append(row);q.call("cont")
                q.call("quit")
        except Exception as e:
            report["error_type"]=type(e).__name__
            if poll_status_live and live_frame_summary:
                report.setdefault("final_frame",{"trigger":"end_of_poll","frame_unavailable":True,"reason":type(e).__name__})
                if virtual_key_hold:
                    report.setdefault("independent_frame",{"trigger":"virtual_1p5s","frame_unavailable":True,"reason":type(e).__name__})
        finally:
            natural_exit=p.poll()
            if natural_exit is None and report.get("error_type") in ("ConnectionResetError","ConnectionAbortedError","BrokenPipeError","EOFError"):
                try:natural_exit=p.wait(timeout=.5)
                except subprocess.TimeoutExpired:pass
            report['process_exit_before_cleanup']=natural_exit
            if natural_exit is not None:
                report['process_exit_hex']=hex(natural_exit & 0xffffffff)
            if natural_exit is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            for row,w,h,pixels in pending_frame_inspections:
                row["frame_inspection"]=inspect_ppm_frame(w,h,pixels,root)
            if stderr.exists():
                # Classify known host failures only, never export stderr text.
                with stderr.open('rb') as stream:
                    stream.seek(0,2);size=stream.tell()
                    stream.seek(max(0,size-65536))
                    tail=stream.read().decode('utf-8','replace').lower()
                categories={"assertion":("assertion failed","assertion failure","assertion `"),
                    "invalid_guest_clock":("bad icount read","can_do_io","icount_get"),
                    "access_violation":("access violation","segmentation fault","0xc0000005"),
                    "abort":("abort","aborted"),"tcg_error":("tcg fatal","tcg error","tcg_gen"),
                    "allocation":("out of memory","cannot allocate","bad allocation")}
                report['host_stderr_categories']=[label for label,terms in categories.items() if any(term in tail for term in terms)]
                report['host_stderr_bytes']=size
            if screen_acceptance:
                if debug.exists():
                    with debug.open("r",encoding="utf-8",errors="replace") as stream:
                        report["pcf8812_ddram"]=summarize_pcf8812(stream)
                report["unchanged_image"]=flash.read_bytes()==original
            elif lcd_calls and debug.exists():
                with debug.open("r",encoding="utf-8",errors="replace") as stream:
                    report["lcd_calls"]=lcd.summarize(stream,original,low_maps=private_low_maps,control_kind=lcd_ram_control,nor_categories=lcd_nor_categories)
                report["unchanged_image"]=flash.read_bytes()==original
            elif debug.exists():
                with debug.open('r',encoding='utf-8',errors='replace') as stream:
                    report['pcf8812_ddram']=summarize_pcf8812(stream)
                if display_origin:
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        report["display_trace"]=summarize_display_trace(stream)
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        report["display_differential"]=summarize_display_differential(stream)
                if mmio_diff:
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        events,lost=parse_mmio(stream)
                    report['mmio_diff']=summarize_mmio(events,lost)
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        report['mmio_diff']['model_events']=summarize_model(stream)
                    report['mmio_diff']['transactions']=summarize_transactions(events,report['mmio_diff']['model_events'])
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        report['mmio_diff']['provenance']=summarize_provenance(stream,events)
                    with debug.open('r',encoding='utf-8',errors='replace') as stream:
                        report['mmio_diff']['xbus_ram']=summarize_xbus_ram(stream,events)
                from collections import Counter,deque
                counts=Counter();flash_phase_counts=Counter();nor_events=[];nor_counts=Counter();flash_phase='before_first_complete_error_raster';sites=Counter();last_io=deque(maxlen=48);fault_accesses=[];exi_controls=deque(maxlen=64);actual_codes=[];wire_address_counts=Counter();wire_writes=0;secsi_routes=Counter();p7_bits=Counter();p7_inputs=Counter();watchdog_edges=[];pmic_access=[];pmic_bus=[];i2c_rxb=[];pmic_path=[];pmic_insns=[];pmic_writes=[];pmic_lifetime=[];pmic_counts=Counter();c55_cc7_marks=[];pcl_marks=[];protection_read_marks=[];ssc_control_marks=[];ssc_transmit_count=0;ssc_completion_marks=[];capcom2_access=Counter();compare_events=[];compare_programs=[];cc22_ic54_counts=Counter();hardware_access=Counter();hardware_group=Counter();undefined_autoselect=Counter();mc60_status_seen=False;amd_autoselect_marks=[]
                # Hypothetical P6.12 clock / P6.13 data. Decode only standard
                # I2C device addresses and ACK flags; never emit data payloads.
                latch=direction=0;pull=(p6_pulls&3)<<12;prev_bits=(pull>>12)&3
                active=False;bits=[];byte_count=0;address=None;transactions=[];ack_counts=Counter()
                def finish_bus():
                    if byte_count:
                        transactions.append({"device_address":address,"byte_count":byte_count,
                                             "acks":dict(ack_counts)})
                    ack_counts.clear()
                for line in debug.open("r",encoding="utf-8",errors="replace"):
                    nor=re.search(r"egold-nor-program ns=(-?\d+) event=(setup|submit|complete) failed=([01])",line)
                    if nor:
                        nor_counts[(nor[2],int(nor[3]))]+=1
                        if len(nor_events)<256:nor_events.append({"virtual_ns":int(nor[1]),"event":nor[2],"failed":bool(int(nor[3]))})
                    raster=re.search(r"\begold-pcf8812-aggregate bytes=(\d+)\b",line)
                    if raster and int(raster[1])>=1632 and flash_phase=="before_first_complete_error_raster":
                        flash_phase="after_second_raster_before_b102"
                    if re.search(r"egold-c55-cc7 virtual_ns=-?\d+ pc=[0-9a-fA-F]+ code=b102\b",line,re.I):
                        flash_phase="after_b102"
                    life=re.search(r"egold-pmic-lifetime ns=(-?\d+) event=(store|read|overwrite) slot=([0-2]) region=(\d+) mask=([1-3]) tb=([0-9a-fA-F]+) pc=([0-9a-fA-F]+)",line)
                    if life and len(pmic_lifetime)<15:
                        pmic_lifetime.append({"virtual_ns":int(life[1]),"event":life[2],"slot":int(life[3]),"region":int(life[4]),"byte_mask":int(life[5]),"tb":hex(int(life[6],16)),"pc":hex(int(life[7],16)) if int(life[7],16) else None})
                    insn=re.search(r"egold-pmic-insn virtual_ns=(-?\d+) serial=(\d+) pc=([0-9a-fA-F]+) kind=(\d+) op=(\d+)",line)
                    if insn and len(pmic_insns)<8192:
                        pmic_insns.append({"virtual_ns":int(insn[1]),"serial":int(insn[2]),"pc":hex(int(insn[3],16)),"kind":int(insn[4]),"op":int(insn[5])})
                    wr=re.search(r"egold-pmic-(gpr|store) virtual_ns=(-?\d+) serial=(\d+) pc=([0-9a-fA-F]+) kind=(\d+) src=(\d+) public=([0-9a-fA-F]+) writer_pc=([0-9a-fA-F]+) writer_serial=(\d+)",line)
                    if wr and len(pmic_writes)<8192:
                        pmic_writes.append({"type":wr[1],"virtual_ns":int(wr[2]),"serial":int(wr[3]),"pc":hex(int(wr[4],16)),"kind":int(wr[5]),"source_kind":int(wr[6]),"public_source":hex(int(wr[7],16)) if int(wr[7],16) else None,"writer_pc":hex(int(wr[8],16)) if int(wr[8],16) else None,"writer_serial":int(wr[9])})
                    tb=re.search(r"egold-pmic-path virtual_ns=(-?\d+) serial=(\d+) tb=([0-9a-fA-F]+)",line)
                    if tb and len(pmic_path)<16384:
                        pmic_path.append({"virtual_ns":int(tb[1]),"serial":int(tb[2]),"tb":hex(int(tb[3],16))})
                    rx=re.search(r"egold-i2c-rxb virtual_ns=(-?\d+) pc_valid=([01]) pc=([0-9a-fA-F]+)",line)
                    if rx and len(i2c_rxb)<256:
                        i2c_rxb.append({"virtual_ns":int(rx[1]),"pc":hex(int(rx[3],16)) if rx[2]=="1" else None})
                    ptr=re.search(r"egold-pmic-pointer virtual_ns=(-?\d+) reg=([0-9a-fA-F]{2})",line)
                    bus=re.search(r"egold-pmic-bus virtual_ns=(-?\d+) event=([0-4])",line)
                    if len(pmic_bus)<256:
                        if ptr:pmic_bus.append({"virtual_ns":int(ptr[1]),"event":"select_register","register":hex(int(ptr[2],16))})
                        elif bus:pmic_bus.append({"virtual_ns":int(bus[1]),"event":("start_read","start_write","start_write_async","finish","nack")[int(bus[2])]})
                    pm=re.search(r"egold-pmic-access virtual_ns=(-?\d+) rw=([RW]) reg=([0-9a-fA-F]{2}) category=(irq|charge|register|outside)",line)
                    if pm:
                        pmic_counts[(pm[2],pm[3],pm[4])]+=1
                        if len(pmic_access)<256:
                            pmic_access.append({"virtual_ns":int(pm[1]),"rw":pm[2],"register":hex(int(pm[3],16)),"category":pm[4]})
                    wdog=re.search(r"egold-watchdog-edge virtual_ns=(-?\d+) interval_ns=(-?\d+) level=([01]) running=([01])",line)
                    if wdog and len(watchdog_edges)<64:
                        watchdog_edges.append(dict(zip(("virtual_ns","interval_ns","level","running"),map(int,wdog.groups()))))
                    cm=re.search(r"egold-capcom2-match count=(\d+) virtual_ns=(-?\d+)",line)
                    if cm and len(compare_events)<256:
                        compare_events.append({"count":int(cm[1]),"virtual_ns":int(cm[2])})
                    cp=re.search(r"egold-capcom2-program count=(\d+) virtual_ns=(-?\d+) scheduled=([01]) delay_ns=(-?\d+)(?: relative_to_current=(-?\d+) relative_to_read=(-?\d+) read_age_ns=(-?\d+) clock_hz=(\d+))?",line)
                    if cp and len(compare_programs)<256:
                        row={"count":int(cp[1]),"virtual_ns":int(cp[2]),"scheduled":cp[3]=="1","delay_ns":int(cp[4])}
                        if cp[5] is not None:row.update({"relative_to_current":int(cp[5]),"relative_to_read":int(cp[6]),"read_age_ns":int(cp[7]),"clock_hz":int(cp[8])})
                        compare_programs.append(row)
                    ci=re.search(r"egold-cc22-ic54 virtual_ns=(-?\d+) rw=([RW]) enabled=([01]) pending=([01]) level=(\d+)",line)
                    if ci:
                        cc22_ic54_counts[(ci[2],int(ci[3]),int(ci[4]),int(ci[5]))]+=1
                    sm=re.search(r"egold-ssc-control virtual_ns=(-?\d+) pc=([0-9a-fA-F]+) rw=([RW]) en=([01]) master=([01]) busy=([01]) low=(\d+) err=(\d+)",line)
                    if sm and len(ssc_control_marks)<128:
                        row={"virtual_ns":int(sm[1]),"pc":sm[2],"rw":sm[3],"en":int(sm[4]),"master":int(sm[5]),"busy":int(sm[6]),"low":int(sm[7]),"err":int(sm[8])}
                        if not ssc_control_marks or any(row[k]!=ssc_control_marks[-1][k] for k in row if k!="virtual_ns"):
                            ssc_control_marks.append(row)
                    sc=re.search(r"egold-ssc-complete bits=(\d+) loopback=([01]) count=(\d+) virtual_ns=(-?\d+)",line)
                    if sc:
                        bits,loopback,count,virtual_ns=map(int,sc.groups())
                        if 1<=bits<=16 and len(ssc_completion_marks)<512:
                            ssc_completion_marks.append({"bits":bits,"loopback":bool(loopback),"count":count,"virtual_ns":virtual_ns})
                    if "egold-ssc-transmit-event" in line:
                        ssc_transmit_count+=1
                    pcl=re.search(r"egold-pcl-flashin virtual_ns=(-?\d+) pc=([0-9a-fA-F]+) rw=([RW]) cs0_enabled=([01]) cs1_enabled=([01])",line)
                    if pcl and len(pcl_marks)<64:
                        pcl_marks.append({"virtual_ns":int(pcl[1]),"pc":pcl[2],"rw":pcl[3],"cs0_enabled":bool(int(pcl[4])),"cs1_enabled":bool(int(pcl[5]))})
                    protection=re.search(r"egold-protection-region-read region=([01]) virtual_ns=(-?\d+)(?: category=(lock|factory|user) configured=([01]))?",line)
                    if protection:
                        counts["FLASH Intel protection region "+protection[1]+" read"]+=1
                        if len(protection_read_marks)<64:
                            protection_read_marks.append({"region":int(protection[1]),"virtual_ns":int(protection[2]),"category":protection[3],"provisioning_configured":bool(int(protection[4])) if protection[4] is not None else None})
                    mark=re.search(r"egold-c55-cc7 virtual_ns=(-?\d+) pc=([0-9a-fA-F]+) code=([0-9a-fA-F]{4})",line)
                    if mark and len(c55_cc7_marks)<64:
                        c55_cc7_marks.append({"virtual_ns":int(mark[1]),"pc":mark[2],"code":mark[3]})
                    wire_address=re.search(r"GPIO I2C address ([0-9a-f]{2}) (read|write) (ACK|NACK)",line)
                    if wire_address:wire_address_counts[tuple(wire_address.groups())]+=1
                    if "GPIO D0950 shadow write register" in line:wire_writes+=1
                    route=re.search(r"SecSi read route offset=([0-9a-fA-F]{8}) mapped=([0-9a-fA-F]{8}) backing=(secsi|array)",line)
                    if route:secsi_routes[tuple(route.groups())]+=1
                    pin=re.search(r"egold-p7-bit pc=a0a5c0 bit=(\d+) level=([01])",line)
                    if pin:p7_bits[tuple(pin.groups())]+=1
                    sample=re.search(r"egold-p7-input pc=a0a5c0 flags=([0-9a-fA-F]{4})",line)
                    if sample:p7_inputs[sample[1]]+=1
                    error_code=re.search(r"egold-mc60-status pc=(9d95d4|9b5582) code=([0-9a-fA-F]{4})",line)
                    if error_code:actual_codes.append({"pc":error_code.group(1),"code":error_code.group(2)})
                    control=re.search(r"egold-exi-control pc=([0-9a-fA-F]+) reg=(ffcc|ffce|ffd6|f134|f136|f1c0|f1da|ff94) rw=([RW]) flags=([0-9a-fA-F]{4})",line)
                    if control:
                        row=tuple(control.groups())
                        if not exi_controls or exi_controls[-1]!=row:exi_controls.append(row)
                        if row[2]=="W" and row[1] in ("ffcc","ffce"):
                            value=int(row[3],16)
                            if row[1]=="ffcc":latch=value
                            else:direction=value
                            now_bits=((latch&direction)|(pull&~direction))>>12&3
                            old_clock,old_data=bool(prev_bits&1),bool(prev_bits&2)
                            clock,data=bool(now_bits&1),bool(now_bits&2)
                            if old_clock and clock and old_data and not data:
                                if active:finish_bus()
                                active=True;bits=[];byte_count=0;address=None
                            elif old_clock and clock and not old_data and data:
                                if active:finish_bus()
                                active=False;bits=[];byte_count=0;address=None
                            elif active and not old_clock and clock:
                                bits.append(int(data))
                                if len(bits)==9:
                                    if byte_count==0:
                                        addr_byte=sum(bit<<(7-i) for i,bit in enumerate(bits[:8]))
                                        address={"address7":addr_byte>>1,"read":bool(addr_byte&1)}
                                    ack_counts["nack" if bits[8] else "ack"]+=1
                                    byte_count+=1;bits=[]
                            prev_bits=now_bits
                    marker=re.search(r"egold-io-address pc=([0-9a-fA-F]+) addr=([0-9a-fA-F]+) rw=([RW])",line)
                    if marker:
                        row=tuple(marker.groups())
                        if hardware_aggregate:
                            address=int(row[1],16);hardware_access[(row[1].lower(),row[2])]+=1
                            if address in (0xe806,0xef3a,0xef3e,0xf1b2):group="candidate mailbox"
                            elif 0xef80<=address<0xefc0:group="SCCU window"
                            elif 0xe000<=address<0xe080:group="TPU window"
                            elif 0xec08<=address<0xed00:group="I2C window"
                            elif address==0xffd8:group="unknown FFD8"
                            elif address==0xf1d4:group="unknown F1D4"
                            else:group="other selected hardware"
                            hardware_group[(group,row[2])]+=1
                        if row[1].lower() in ('f050','f052','f054','f056','fe6c','ff20','ff22','ff24','f16a','f16c','f16e'):
                            capcom2_access[(row[1].lower(),row[2])]+=1
                        if not last_io or last_io[-1]!=row:last_io.append(row)
                        if row[1].lower()=="fe8e" and row[2]=="W":
                            if model.startswith("MC60 FW10") and row[0].lower()=="fbd6":mc60_status_seen=True
                            fault_accesses.append({"status_write_pc":row[0],"preceding_hardware_access":list(last_io),"preceding_exi_controls":list(exi_controls)})
                    trap=re.search(r"c166: trap ([0-9a-fA-F]+) at ([0-9a-fA-F]+)",line)
                    if trap:sites[tuple(trap.groups())]+=1
                    for label in ("power-off, watchdog edge is early","power-off, watchdog edge is late","LCD reset released","startup mailbox command","startup mailbox completion","unimplemented DSP command"):
                        if label in line:counts[label]+=1
                    if "[FLASH0]" in line:
                        # Native autoselect fallback logs only a public flash
                        # register index, never the array or SecSi content.
                        if native_flash and chip=="amd":
                            amd_mark=re.search(r"egold-amd-autoselect virtual_ns=(-?\d+) index=([0-9a-fA-F]{2})(?: pc_valid=([01]) pc=([0-9a-fA-F]+))?",line)
                            if amd_mark and len(amd_autoselect_marks)<64 and int(amd_mark[2],16)<=15:
                                amd_autoselect_marks.append({"virtual_ns":int(amd_mark[1]),"index":hex(int(amd_mark[2],16)),"pc":hex(int(amd_mark[4],16)) if amd_mark[3]=="1" else None})
                            undefined=re.search(r"\bautoselect read ([0-9a-fA-F]{2})\b",line)
                            if undefined:undefined_autoselect[(int(undefined[1],16),not mc60_status_seen)]+=1
                        for label in ("SecSi sector mode","read array mode","autoselect mode","egold-pcl-blocked-write"):
                            if label in line:counts["FLASH "+label]+=1;break
                        # Count only the transaction category. Never retain
                        # an OTP/protection word, address, serial or payload.
                        for marker,label in (("cmd read devid","Intel ID command"),("cmd read cfi","Intel CFI command"),("vendor id:","Intel manufacturer ID read"),("device id:","Intel device ID read"),("lock status:","Intel lock status read"),(" OTP0 ","Intel protection region 0 read"),(" OTP1 ","Intel protection region 1 read"),("read unknown cfi index","Intel unsupported query"),("is not declared by CFI, ignored","Intel unsupported command")):
                            if marker in line:counts["FLASH "+label]+=1;break
                        # Distinguish actual array-lock configuration from
                        # the many read-only lock-status queries. Aggregate
                        # standard command names only, no values or addresses.
                        for marker,label in (("cmd block lock or read configuration","ordinary lock/config setup"),
                            (" lock block ","ordinary block lock"),(" unlock block ","ordinary block unlock"),
                            (" lock-down block ","ordinary block lock-down"),
                            ("cmd program word","ordinary word program setup"),("cmd buffered program","ordinary buffer program setup"),
                            ("cmd block erase","ordinary block erase setup"),("cmd clear status","clear status"),
                            ("cmd read status","read status"),("cmd suspend","suspend"),("cmd resume","resume")):
                            if marker in line:
                                counts["FLASH Intel "+label]+=1
                                flash_phase_counts[(flash_phase,label)]+=1
                                break
                        if "buffered program finished" in line:flash_phase_counts[(flash_phase,"buffer data accepted")]+=1
                        rejected=re.search(r"command ([0-9a-fA-F]+) is not declared by CFI, ignored",line)
                        if rejected:
                            # Expose only known standard flash command classes;
                            # an arbitrary unrecognized wider value is never logged.
                            raw=rejected[1].lower().lstrip("0") or "0"
                            known={"f0":"AMD reset","98":"CFI query","90":"device ID","ff":"Intel read array","aa":"AMD unlock first","55":"AMD unlock second","50":"Intel clear status","70":"Intel read status","60":"Intel lock setup","40":"Intel program setup","10":"Intel alternate program","20":"erase setup","d0":"confirm","b0":"suspend","e8":"buffer write","c0":"protection programming command"}
                            if raw in known:counts["FLASH unsupported "+known[raw]]+=1
                            elif len(raw)==4 and raw[:2]==raw[2:] and raw[:2] in known:counts["FLASH unsupported repeated-byte "+known[raw[:2]]]+=1
                            elif len(raw)<=4 and raw[-2:] in ("90","98","ff","70","50"):
                                counts["FLASH unsupported public read-command low byte "+known[raw[-2:]]]+=1
                            else:counts["FLASH unsupported other encoding"]+=1
                    if "[LCD0]" in line:
                        m=re.search(r"\bWR ([0-9a-fA-F]{2}) cd=1\b",line)
                        if m:counts["LCD command "+m.group(1).upper()]+=1
                report["flash_undefined_autoselect_indices"]=[{"index":hex(index),"before_mc60_status":before,"count":n} for (index,before),n in undefined_autoselect.most_common(32)]
                report["amd_autoselect_marks"]=amd_autoselect_marks
                report["secsi_read_routes"]=[{"offset":a,"mapped":b,"backing":c,"count":n} for (a,b,c),n in secsi_routes.most_common(32)]
                report["observed_p7_bits"]=[{"bit":int(bit),"level":int(level),"count":n} for (bit,level),n in p7_bits.items()]
                report["observed_p7_inputs"]=dict(p7_inputs)
                report["event_counts"]=dict(counts)
                report["ordinary_nor_program_timing"]={"events":nor_events,"counts":[{"event":event,"failed":bool(failed),"count":n} for (event,failed),n in sorted(nor_counts.items())],"cap_reached":sum(nor_counts.values())>len(nor_events),"note":"native ordinary device model events only; not physical flash measurements"}
                report["ordinary_flash_command_phases"]={"counts":[{"phase":phase,"category":category,"count":n} for (phase,category),n in sorted(flash_phase_counts.items())],
                    "note":"ordered native command logger phases relative to second complete PCF raster count 1632 and B102; no address, data or exact command timestamps"} 
                report["watchdog_edges"]=watchdog_edges
                report["pmic_access_marks"]=pmic_access
                report["pmic_bus_marks"]=pmic_bus
                report["i2c_rxb_marks"]=i2c_rxb
                pm_reads=[row for row in pmic_access if row["rw"]=="R"]
                link=[]
                for i,row in enumerate(pm_reads):
                    start=row["virtual_ns"];end=pm_reads[i+1]["virtual_ns"] if i+1<len(pm_reads) else start+200000
                    window=[rx for rx in i2c_rxb if start<=rx["virtual_ns"]<min(end,start+200000)]
                    link.append({"register":row["register"],"category":row["category"],
                                 "device_read_ns":start,"rxb_reads":window,
                                 "observation":"temporal correlation; no data provenance"})
                report["pmic_rxb_correlations"]=link
                paths=[]
                for row in link:
                    if row["register"] not in ("0x0","0x2d","0x2e"):continue
                    for rx in row["rxb_reads"]:
                        if rx["pc"]!="0x90a79e":continue
                        ns=rx["virtual_ns"]
                        previous=[x for x in pmic_path if ns-50000<=x["virtual_ns"]<=ns][-8:]
                        following=[x for x in pmic_path if ns<x["virtual_ns"]<=ns+50000][:32]
                        paths.append({"register":row["register"],"rxb_ns":ns,
                                      "preceding_tbs":previous,"following_tbs":following,
                                      "warning":"actual executed TB order only, not data dependency"})
                report["pmic_rxb_paths"]=paths
                report["pmic_result_lifetime"]={"events":pmic_lifetime,"cap_reached":len(pmic_lifetime)>=15,"note":"first normal data read and ordinary overwrite at the same canonical local-SRAM backing offset before 600 ms; includes ordinary aliases but excludes PEC and odd-word helper access"}
                report["pmic_rxb_sources"]=[{"register":row["register"],"rxb_ns":row["rxb_ns"],
                    "instructions":[x for x in pmic_insns if row["rxb_ns"]-1000<=x["virtual_ns"]<=row["rxb_ns"]+20000][:128],
                    "writes":[x for x in pmic_writes if row["rxb_ns"]-1000<=x["virtual_ns"]<=row["rxb_ns"]+20000][:128],
                    "note":"bounded actual ordinary source metadata, not full value dependence"} for row in paths]
                life_links=[]
                for event in pmic_lifetime:
                    if event["event"]!="store":continue
                    matches=[row["register"] for row in report["pmic_rxb_sources"]
                        if any(w["type"]=="store" and w["pc"]=="0x9444c2" and w["virtual_ns"]==event["virtual_ns"] for w in row["writes"])]
                    life_links.append({"slot":event["slot"],"register":matches[0] if len(matches)==1 else None,"matches":len(matches)})
                report["pmic_result_lifetime"]["source_links"]=life_links
                report["pmic_path_observation"]={"retained":len(pmic_path),"cap_reached":len(pmic_path)>=16384,
                    "first_ns":pmic_path[0]["virtual_ns"] if pmic_path else None,
                    "last_ns":pmic_path[-1]["virtual_ns"] if pmic_path else None}
                report["pmic_access_counts"]=[{"rw":rw,"register":hex(int(reg,16)),"category":category,"count":n} for (rw,reg,category),n in sorted(pmic_counts.items())]
                report["c55_cc7_marks"]=c55_cc7_marks
                report["pcl_marks"]=pcl_marks
                report["protection_read_marks"]=protection_read_marks
                report["ssc_control_marks"]=ssc_control_marks
                report["ssc_transmit_count"]=ssc_transmit_count
                report["ssc_completion_marks"]=ssc_completion_marks
                report["capcom2_access_counts"]=[[list(k),v] for k,v in sorted(capcom2_access.items())]
                report["capcom2_compare_events"]=compare_events
                report["capcom2_compare_programs"]=compare_programs
                if hardware_aggregate:
                    report["hardware_access_top"]=[[list(k),v] for k,v in hardware_access.most_common(128)]
                    report["hardware_group_counts"]=[[list(k),v] for k,v in sorted(hardware_group.items())]
                report["cc22_ic54_field_counts"]=[{"rw":k[0],"enabled":bool(k[1]),"pending":bool(k[2]),"level":k[3],"count":v} for k,v in sorted(cc22_ic54_counts.items())]
                report["trap_sites"]=[[list(k),v] for k,v in sites.most_common(16)]
                report["last_hardware_io"]=list(last_io)
                report["status_write_io"] = fault_accesses[-16:] if narrow_cc7_trace or c55_peripheral_trace else fault_accesses[-3:]
                if narrow_cc7_trace or c55_peripheral_trace:
                    report["cc7_write_sites"]=[row["status_write_pc"] for row in fault_accesses[-32:]]
                report["external_irq_controls"]=list(exi_controls)
                if active:finish_bus()
                if not gpio_i2c:report["hypothetical_p6_i2c_transactions"]=transactions[:32]
                report["actual_gpio_i2c_address_counts"]=[[list(k),v] for k,v in wire_address_counts.items()]
                report["actual_gpio_i2c_shadow_write_count"]=wire_writes
                report["actual_error_code_writes"]=actual_codes[:8]
    return report
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("qemu",type=pathlib.Path);a.add_argument("board",type=pathlib.Path);a.add_argument("image",type=pathlib.Path)
    a.add_argument("--lcd-calls",action="store_true")
    a.add_argument("--model",required=True);a.add_argument("--report",type=pathlib.Path,required=True);a.add_argument("--chip",choices=("amd","intel","intel-j3","both"),default="both");a.add_argument("--extended",action="store_true");a.add_argument("--psram-mib",type=float,choices=(0.5,1,2),default=2);a.add_argument("--no-io-trace",action="store_true");a.add_argument("--p6-pulls",type=int,choices=(0,1,2,3),default=0);a.add_argument("--status-break",action="store_true");a.add_argument("--gpio-i2c",action="store_true");a.add_argument("--p8-14-high",action="store_true");a.add_argument("--poll-status-live",action="store_true");a.add_argument("--secsi-alias",action="store_true");a.add_argument("--p7-10-low",action="store_true");a.add_argument("--p7-12-high",action="store_true");a.add_argument("--p7-13-high",action="store_true");a.add_argument("--c55-bus-break",action="store_true");a.add_argument("--c55-sram-cs2",action="store_true");a.add_argument("--narrow-cc7-trace",action="store_true");a.add_argument("--c55-peripheral-trace",action="store_true");a.add_argument("--c55-pcl-gate",action="store_true");a.add_argument("--vcpu-timers",action="store_true");a.add_argument("--live-frame-summary",action="store_true");a.add_argument("--capcom2-live-mode",action="store_true");a.add_argument("--virtual-key-hold",action="store_true");a.add_argument("--capcom2-itc-trace",action="store_true");a.add_argument("--capcom2-start-reload",action="store_true");a.add_argument("--hardware-aggregate",action="store_true");a.add_argument("--mmio-diff",action="store_true");a.add_argument("--b102-path",action="store_true");a.add_argument("--builtin-b102-path",action="store_true");a.add_argument("--ssc-half-duplex-tx",action="store_true");a.add_argument("--inspect-frame",action="store_true");a.add_argument("--capture-dir",type=pathlib.Path);a.add_argument("--tcg-cache-mib",type=int,choices=(0,16,32,64,128,256),default=0);a.add_argument("--host-timeout",type=int,choices=(30,60,120,180),default=30);a.add_argument("--native-i2c",action="store_true");a.add_argument("--native-flash",action="store_true");a.add_argument("--j3a-timing-reference",action="store_true");a.add_argument("--display-origin",action="store_true");a.add_argument("--lcd-ram-control",action="store_true");a.add_argument("--lcd-nor-categories",action="store_true");a.add_argument("--screen-acceptance",action="store_true");x=a.parse_args()
    if x.lcd_nor_categories and not x.lcd_ram_control:a.error("--lcd-nor-categories requires --lcd-ram-control")
    if x.lcd_ram_control and not x.lcd_calls:a.error("--lcd-ram-control requires --lcd-calls")
    if x.display_origin and (not x.poll_status_live or not x.virtual_key_hold or x.builtin_b102_path):a.error("--display-origin requires live virtual timing and exclusive native trace")
    if x.mmio_diff and not x.c55_peripheral_trace:a.error("--mmio-diff requires --c55-peripheral-trace")
    if (x.b102_path or x.builtin_b102_path) and not (x.mmio_diff and x.vcpu_timers):a.error("B102 path requires --mmio-diff and --vcpu-timers")
    if x.b102_path and x.builtin_b102_path:a.error("Choose only one B102 diagnostic")
    results=[trial(x.qemu,x.board,x.image,k,x.model,x.extended,x.psram_mib,not x.no_io_trace,x.p6_pulls,x.status_break,x.gpio_i2c,x.p8_14_high,x.poll_status_live,x.secsi_alias,x.p7_10_low,x.p7_12_high,x.p7_13_high,x.c55_bus_break,x.c55_sram_cs2,x.narrow_cc7_trace,x.c55_peripheral_trace,x.c55_pcl_gate,x.vcpu_timers,x.live_frame_summary,x.capcom2_live_mode,x.virtual_key_hold,x.capcom2_itc_trace,x.capcom2_start_reload,x.hardware_aggregate,x.mmio_diff,x.b102_path,x.builtin_b102_path,x.ssc_half_duplex_tx,x.inspect_frame,x.capture_dir,x.tcg_cache_mib,x.host_timeout,x.native_i2c,x.native_flash,x.j3a_timing_reference,x.display_origin,x.lcd_calls,x.lcd_ram_control,x.lcd_nor_categories,x.screen_acceptance) for k in (("amd","intel") if x.chip=="both" else (x.chip,))]
    if x.screen_acceptance:
        results=[public_screen_acceptance(row) for row in results]
    elif x.lcd_calls:
        from lcd_call_trace import public_result
        results=[public_result(row) for row in results]
    s=json.dumps(results,indent=2);x.report.write_text(s+"\n",encoding="utf-8");print(s)
