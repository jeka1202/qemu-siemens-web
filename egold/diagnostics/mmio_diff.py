"""Read-only E-Gold MMIO trace summarizer. No guest writes or response synthesis.

Only fixed candidate MMIO addresses are accepted. Values stay in memory; the
public summary contains no raw values, guest memory or program code.
A repeated read is evidence for a polling candidate, not a decoded branch.
"""
import argparse
from collections import Counter
from dataclasses import dataclass
import json
import re
from pathlib import Path

def summarize_pcf8812(lines):
    """Payload-free accepted DDRAM byte count across observed reset epochs."""
    explicit_resets=implicit_resets=samples=total=max_epoch=current=0
    select_events=cd_events=route_calls=0
    ddram_timeline=[]
    route=Counter();ssc_dispatch=Counter();ssc_config=Counter();ssc_config_examples=[]
    pin_state={};pin_last_change={};pin_counts={};gpio_events=timed_bus_dispatches=0
    for line in lines:
        pin=re.search(r"\begold-gpio-state virtual_ns=(-?\d+) port=(\d+) bit=(\d+) func=([0-3]) dir=([01]) level=([01])",line)
        if pin:
            ns,port,bit,func,direction,level=map(int,pin.groups())
            if 0<=port<=8 and 0<=bit<16:
                key=(port,bit)
                state=(func,direction,level)
                if key in pin_state and pin_state[key]!=state:
                    pin_last_change[key]=ns
                pin_state[key]=state
                gpio_events+=1
            continue
        cfg=re.search(r"\begold-ssc-config old_en=([01]) en=([01]) master=([01]) lb=([01]) bits=(\d+) virtual_ns=(-?\d+)",line)
        if cfg:
            old_en,en,master,lb,bits,ns=map(int,cfg.groups())
            if 1<=bits<=16:
                key=(old_en,en,master,lb,bits)
                ssc_config[key]+=1
                if len(ssc_config_examples)<128 and (not ssc_config_examples or key!=ssc_config_examples[-1][0]):
                    ssc_config_examples.append((key,ns))
            continue
        dispatch=re.search(r"\begold-ssc-dispatch route=([0123]) bits=(\d+)(?: virtual_ns=(-?\d+))?\b",line)
        if dispatch and 1<=int(dispatch[2])<=16:
            r,bits=int(dispatch[1]),int(dispatch[2])
            ssc_dispatch[(r,bits)]+=1
            if r in (1,3) and dispatch[3] is not None:
                ns=int(dispatch[3]);timed_bus_dispatches+=1
                for key,(func,direction,level) in pin_state.items():
                    if func!=0 or not direction:continue
                    sample=pin_counts.setdefault(key,Counter())
                    sample["high" if level else "low"]+=1
                    if key in pin_last_change and 0<=ns-pin_last_change[key]<=100000:
                        sample["near_state_change"]+=1
            continue
        if re.search(r"\begold-pcf8812-select selected=[01]\b",line):
            select_events+=1
            continue
        if re.search(r"\begold-pcf8812-cd command=[01]\b",line):
            cd_events+=1
            continue
        transfer=re.search(r"\begold-pcf8812-route selected=([01]) command=([01]) reset=([01]) framed=([012]) words=(\d+)\b",line)
        if transfer:
            selected,command,reset,framed,words=map(int,transfer.groups())
            route_calls+=1
            route["selected_words" if selected else "deselected_words"]+=words
            if selected:
                route["selected_command_words" if command else "selected_data_words"]+=words
                if reset:route["selected_reset_words"]+=words
                if framed==1:route["selected_framed_words"]+=words
            continue
        if re.search(r"\begold-pcf8812-reset\b",line):
            explicit_resets+=1
            current=0
            continue
        match=re.search(r"\begold-pcf8812-aggregate bytes=(\d+)(?: virtual_ns=(-?\d+))?\b",line)
        if not match:continue
        count=int(match[1])
        samples+=1
        if count<current:
            implicit_resets+=1
            current=0
        if match[2] is not None and len(ddram_timeline)<128 and count>current:
            ddram_timeline.append({"virtual_ns":int(match[2]),"epoch":explicit_resets+implicit_resets,"bytes":count,"delta":count-current})
        total+=count-current
        current=count
        max_epoch=max(max_epoch,count)
    known={(3,11),(4,2),(8,13)}
    toggling=[(key,v) for key,v in pin_counts.items() if v["high"] and v["low"]]
    toggling.sort(key=lambda a:(-a[1]["near_state_change"],-min(a[1]["high"],a[1]["low"]),a[0]))
    selected=[key for key,_ in toggling[:24]]
    selected += [key for key in sorted(known) if key not in selected]
    gpio_context={"gpio_state_events":gpio_events,"timed_bus_dispatches":timed_bus_dispatches,
        "toggling_driven_pins":len(toggling),
        "pins":[{"pin":f"P{p}.{b}","high_transfers":pin_counts.get((p,b),{}).get("high",0),
                 "low_transfers":pin_counts.get((p,b),{}).get("low",0),
                 "not_gpio_output_or_unobserved_transfers":timed_bus_dispatches-sum(pin_counts.get((p,b),{}).get(x,0) for x in ("high","low")),
                 "transfers_with_state_change_within_100us":pin_counts.get((p,b),{}).get("near_state_change",0),
                 "inherited_lcd_pin":(p,b) in known} for p,b in selected],
        "note":"GPIO latch and direction/function in the model at SSC completion. Correlation only; no physical pin assignment."}
    return {"reset_events":explicit_resets,"implicit_counter_resets":implicit_resets,
            "aggregate_samples":samples,"accepted_bytes_observed":total,"ddram_timeline":ddram_timeline,
            "max_bytes_per_observed_epoch":max_epoch,"final_epoch_bytes":current,
            "trace_observed":bool(explicit_resets or samples or route_calls or select_events or cd_events),
            "routing":{"select_transitions":select_events,"cd_transitions":cd_events,"target_calls":route_calls,
                       **{key:route[key] for key in ("selected_words","deselected_words","selected_command_words","selected_data_words","selected_reset_words","selected_framed_words")}},
            "gpio_context":gpio_context,
            "ssc_dispatch":{"completed":sum(ssc_dispatch.values()),
                            "categories":[{"route":("loopback","external_bus","unsupported","loopback_with_external_tx")[r],"bits":b,"count":n}
                                          for (r,b),n in sorted(ssc_dispatch.items())],
                            "config_counts":[{"old_en":o,"en":e,"master":m,"lb":l,"bits":b,"count":n} for (o,e,m,l,b),n in sorted(ssc_config.items())],
                            "config_examples":[{"old_en":k[0],"en":k[1],"master":k[2],"lb":k[3],"bits":k[4],"virtual_ns":ns} for k,ns in ssc_config_examples],
                            "note":"SSC model completion decisions; not physical device evidence."},
            "note":"Counts accepted by the emulated panel; not physical hardware or a recognizable frame."}

ADDRESSES = frozenset((0xe806, 0xef3a, 0xef3e, 0xf1b2, 0xffd8, 0xf1d4, 0xff9a))
STATUS_BITS = {0xe806: 0x8000, 0xef3a: 1, 0xef3e: 1, 0xf1b2: 1, 0xff9a: 0xc0}
LIMIT = 65536
PATTERN = re.compile(r"egold-mmio ns=(\d+) pc=([0-9a-f]+) addr=([0-9a-f]+) width=(\d+) rw=([RW]) value=([0-9a-f]+)", re.I)

@dataclass(frozen=True)
class Access:
    ns: int
    pc: int
    address: int
    width: int
    rw: str
    value: int

def parse(lines):
    events = []
    dropped = 0
    for line in lines:
        if "egold-mmio truncated" in line:
            dropped += 1
            continue
        m = PATTERN.search(line)
        if not m:
            continue
        ns, pc, addr, width, rw, val = m.groups()
        event = Access(int(ns), int(pc,16), int(addr,16), int(width), rw.upper(), int(val,16))
        if event.address not in ADDRESSES or event.width not in (1,2,4):
            continue
        if not 0 <= event.value < 1 << (8*event.width):
            continue
        if len(events) < LIMIT:
            events.append(event)
        else:
            dropped += 1
    return events, dropped

def summary(events, dropped=0, source="emulator"):
    sites = {}
    previous = {}
    previous_key = None
    streak = 0
    stable = 0
    last_value = None
    transitions = Counter()
    potential_requests = 0
    pulse = None
    select = None
    for e in events:
        k = (e.pc,e.address,e.width,e.rw)
        row = sites.setdefault(k, {"pc":hex(e.pc),"address":hex(e.address),"width":e.width,
            "rw":e.rw,"count":0,"changed_value_count":0,"max_consecutive":0,
            "max_stable_reads":0,"first_ns":e.ns,"last_ns":e.ns})
        row["count"]+=1
        row["last_ns"]=e.ns
        if k in previous and previous[k] != e.value:
            row["changed_value_count"]+=1
            # Only changes in hypothesized status bits, never arbitrary values.
            if e.address in STATUS_BITS:
                changes=(previous[k]^e.value)&STATUS_BITS[e.address]
                if changes:
                    transitions[(hex(e.address),e.rw)]+=1
        previous[k]=e.value
        if k==previous_key:
            streak+=1
            stable=stable+1 if e.value==last_value else 1
        else:
            streak=stable=1
        row["max_consecutive"]=max(row["max_consecutive"],streak)
        if e.rw=="R":
            row["max_stable_reads"]=max(row["max_stable_reads"],stable)
        previous_key,last_value=k,e.value
        if e.width==2:
            if e.address==0xef3a:
                select=e.value&1
            if e.address==0xf1b2:
                bit=e.value&1
                if e.rw=="W" and pulse==0 and bit==1 and select==1:
                    potential_requests+=1
                pulse=bit
    ordered=sorted(sites.values(),key=lambda r:(-r["count"],r["pc"],r["address"],r["rw"]))
    polls=sorted((r for r in ordered if r["rw"]=="R" and r["max_stable_reads"]>=3),
                 key=lambda r:-r["max_stable_reads"])
    return {"source":source,"events":len(events),"truncated":bool(dropped),
            "known_dropped_minimum":dropped,"sites":ordered[:128],"site_count":len(ordered),
            "poll_candidates":polls[:32],
            "candidate_status_bit_transitions":[{"address":a,"rw":rw,"count":n}
                for (a,rw),n in sorted(transitions.items())],
            "candidate_request_rising_edges":potential_requests,
            "correlations":summarize_correlations(events),
            "time_order_valid":all(a.ns<=b.ns for a,b in zip(events,events[1:])),
            "interpretation":"Selected CPU MMIO only; candidate bits not verified hardware. No IRQ, shared RAM, or branch-mask inference."}

def summarize_correlations(events):
    """Observed IC41 fields and adjacent F1B2 writes, not inferred IRQ routing."""
    ic41=Counter()
    pairs={}
    last_ic=None
    previous=None
    for e in events:
        if e.address==0xff9a and e.width==2:
            flags=((e.value>>6)&1,(e.value>>7)&1)
            ic41[(e.rw,*flags)]+=1
            last_ic=e
        if (previous and previous.address==e.address==0xf1b2 and
                previous.rw==e.rw=="W" and previous.width==e.width==2 and
                previous.pc!=e.pc and 0<=e.ns-previous.ns<=1000):
            k=(previous.pc,e.pc,previous.value&15,e.value&15)
            delta=e.ns-previous.ns
            row=pairs.setdefault(k,{"first_pc":hex(k[0]),"second_pc":hex(k[1]),
                "first_bit0":k[2]&1,"second_bit0":k[3]&1,
                "first_low4":k[2],"second_low4":k[3],"changed_low4_mask":k[2]^k[3],"count":0,
                "min_ns":delta,"max_ns":delta,"nearby_ic41_preceding":0})
            row["count"]+=1
            row["min_ns"]=min(row["min_ns"],delta)
            row["max_ns"]=max(row["max_ns"],delta)
            if last_ic is not None and 0<=previous.ns-last_ic.ns<=100000:
                row["nearby_ic41_preceding"]+=1
        previous=e
    return {"ic41_fields":[{"rw":rw,"enabled":en,"pending":ir,"count":n}
             for (rw,en,ir),n in sorted(ic41.items())],
            "adjacent_pulse_pairs":sorted(pairs.values(),key=lambda r:-r["count"])[:32],
            "pair_window_ns":1000,"preceding_ic41_window_ns":100000,
            "interpretation":"Observed selected CPU accesses; proximity does not establish an interrupt connection."}

MODEL_PATTERN=re.compile(r"egold-mbox-device ns=(\d+) event=(read|write|accept|complete|unsupported) off=(\d+) select=([01]) busy=([01]) done=([01]) pulse=([01])")
def summarize_model(lines):
    """Separate provisional device callbacks. No guest values, no physical attribution."""
    counts=Counter()
    flags=Counter()
    timeline=[]
    events=0
    truncated=False
    for line in lines:
        if "egold-mbox-device truncated" in line:
            truncated=True
        m=MODEL_PATTERN.search(line)
        if not m:
            continue
        ns,event,off,sel,busy,done,pulse=m.groups()
        off=int(off)
        if off not in (0,2,4,6):
            continue
        events+=1
        counts[(event,off)]+=1
        flags[(event,off,int(sel),int(busy),int(done),int(pulse))]+=1
        if event in ("accept","complete","unsupported") and len(timeline)<256:
            timeline.append({"ns":int(ns),"event":event,"select":int(sel),
                             "busy":int(busy),"done":int(done),"pulse":int(pulse)})
    return {"source":"provisional emulator model (includes debugger access)",
            "events":events,"truncated":truncated,
            "counts":[{"event":ev,"offset":off,"count":n} for (ev,off),n in sorted(counts.items())],
            "flag_counts":[{"event":ev,"offset":off,"select":sel,"busy":b,"done":d,"pulse":p,"count":n}
              for (ev,off,sel,b,d,p),n in sorted(flags.items())],
            "model_transitions":timeline}
 
XRAM_PATTERN=re.compile(r"egold-xbus-ram ns=(\d+) off=([0-9a-f]+) width=(\d+)",re.I)
XRAM_CPU_PATTERN=re.compile(r"egold-xbus-cpu ns=(\d+) off=([0-9a-f]+) width=(\d+) rw=([RW])",re.I)
def summarize_xbus_ram(lines, events):
    """Actual emulator XBUS RAM write callbacks, no payload or CPU attribution.

    Separate ordinary CPU data accesses are also measured when available.
    Odd-word helpers and other access paths remain outside CPU coverage.
    The physical mapping to DSP shared RAM remains an unverified hypothesis.
    """
    writes=[]
    cpu_accesses=[]
    cpu_truncated=False
    truncated=False
    for line in lines:
        if "egold-xbus-ram truncated" in line:
            truncated=True
        if "egold-xbus-cpu truncated" in line:
            cpu_truncated=True
        c=XRAM_CPU_PATTERN.search(line)
        if c:
            ns,off,width,rw=c.groups()
            off,width=int(off,16),int(width)
            if 0<=off<0x400 and width in (1,2):
                if len(cpu_accesses)>=65536:
                    cpu_truncated=True
                else:
                    cpu_accesses.append((int(ns),off,width,rw.upper()))
        m=XRAM_PATTERN.search(line)
        if m:
            ns,off,width=m.groups()
            off,width=int(off,16),int(width)
            if 0<=off<0x400 and width in (1,2):
                if len(writes)>=65536:
                    truncated=True
                else:
                    writes.append((int(ns),off,width))
    pulse=None
    rises=[]
    for e in events:
        if e.address==0xf1b2 and e.width==2:
            bit=(e.value>>3)&1
            if e.rw=="W" and pulse==0 and bit==1:
                rises.append(e.ns)
            pulse=bit
    from bisect import bisect_left,bisect_right
    writes.sort(key=lambda item:item[0])  # keep callback log order at equal timestamps
    times=[t for t,_,_ in writes]
    preceding=[]
    for i,ns in enumerate(rises):
        if i:
            preceding.append(bisect_left(times,ns)-bisect_right(times,rises[i-1]))
    near100=[bisect_left(times,ns)-bisect_left(times,max(0,ns-100000)) for ns in rises]
    def stats(values):
        return {"intervals":len(values),"nonzero":sum(v>0 for v in values),
                "min":min(values) if values else None,"max":max(values) if values else None,
                "total":sum(values)}
    # Count ordered offset/width signatures for disjoint intervals; payload is absent.
    signatures=Counter()
    lead_times={}
    for i,ns in enumerate(rises):
        start=max(ns-100000,rises[i-1]+1) if i else max(0,ns-100000)
        near=writes[bisect_left(times,start):bisect_left(times,ns)]
        sig=tuple((off,width) for _,off,width in near)
        signatures[sig]+=1
        if near:
            lead=ns-near[-1][0]
            b=lead_times.setdefault(sig,[lead,lead])
            b[0]=min(b[0],lead);b[1]=max(b[1],lead)
    groups=[{"offsets":[{"offset":off,"width":width} for off,width in sig[:16]],
             "signature_length":len(sig),"count":n,
             "last_write_lead_ns":lead_times.get(sig)}
            for sig,n in signatures.most_common(32)]
    cpu_counts=Counter((rw,off,width) for _,off,width,rw in cpu_accesses)
    cpu_rw=Counter(rw for _,_,_,rw in cpu_accesses)
    reads=sorted(ns for ns,_,_,rw in cpu_accesses if rw=="R")
    read_before=[bisect_left(reads,ns)-bisect_left(reads,max(0,ns-100000)) for ns in rises]
    read_after=[bisect_right(reads,ns+100000)-bisect_right(reads,ns) for ns in rises]
    intervals=[b-a for a,b in zip(rises,rises[1:])]
    cpu_accesses.sort(key=lambda item:item[0])
    cpu_times=[n for n,_,_,_ in cpu_accesses]
    cpu_signatures=Counter()
    adjacent_pairs=Counter()
    pair_delays={}
    for i,ns in enumerate(rises):
        start=max(ns-100000,rises[i-1]+1) if i else max(0,ns-100000)
        near=cpu_accesses[bisect_left(cpu_times,start):bisect_left(cpu_times,ns)]
        sig=tuple((rw,off,width) for _,off,width,rw in near)
        cpu_signatures[sig]+=1
        for a,b in zip(near,near[1:]):
            if a[3]=="R" and b[3]=="W" and a[1:3]==b[1:3]:
                k=a[1:3];adjacent_pairs[k]+=1
                delay=b[0]-a[0]
                bound=pair_delays.setdefault(k,[delay,delay])
                bound[0]=min(bound[0],delay);bound[1]=max(bound[1],delay)
    callback_counts=Counter((off,width) for _,off,width in writes)
    cpu_write_counts=Counter((off,width) for _,off,width,rw in cpu_accesses if rw=="W")
    from statistics import median
    cpu_report={"source":"ordinary translated CPU data accesses, excludes odd-word helpers and other masters",
        "events":len(cpu_accesses),"truncated":cpu_truncated,"rw_counts":dict(cpu_rw),
        "top_offsets":[{"rw":rw,"offset":off,"width":width,"count":n}
            for (rw,off,width),n in cpu_counts.most_common(32)],
        "read_100us_before_pulse":stats(read_before),"read_100us_after_pulse":stats(read_after),
        "write_offset_count_match":cpu_write_counts==callback_counts,
        "preceding_signature_count":len(cpu_signatures),
        "preceding_signatures":[{"sequence":[{"rw":rw,"offset":off,"width":width} for rw,off,width in sig[:24]],"length":len(sig),"count":n} for sig,n in cpu_signatures.most_common(32)],
        "adjacent_read_write_pairs":[{"offset":off,"width":width,"count":n,"delay_ns":pair_delays[(off,width)]} for (off,width),n in adjacent_pairs.most_common(32)]}
    pulse_intervals={"count":len(intervals),"min_ns":min(intervals) if intervals else None,
        "median_ns":median(intervals) if intervals else None,"max_ns":max(intervals) if intervals else None,
        "rounded_100us_histogram":[{"bin_ns":n*100000,"count":c} for n,c in
            Counter(round(v/100000) for v in intervals).most_common(24)]}
    offsets=Counter((off,width) for _,off,width in writes)
    words={(off&~1) for _,off,_ in writes}
    return {"source":"emulated XBUS RAM write callback, not CPU/physical provenance",
        "writes":len(writes),"truncated":truncated,"first_ns":times[0] if times else None,
        "last_ns":times[-1] if times else None,"unique_word_offsets":len(words),
        "top_offsets":[{"offset":off,"width":width,"count":n}
            for (off,width),n in offsets.most_common(32)],
        "bit3_pulses":len(rises),"pulse_intervals":pulse_intervals,"cpu_data_access":cpu_report,
        "preceding_signature_count":len(signatures),
        "preceding_signatures":groups,"writes_between_pulses":stats(preceding),
        "writes_in_100us_before_pulse":stats(near100),
        "before_first_bit3":bisect_left(times,rises[0]) if rises else None,
        "after_last_bit3":len(times)-bisect_right(times,rises[-1]) if rises else None,
        "warning":"Not shared-RAM mapping proof; no payload or assertion of causation."}

def summarize_transactions(events, model_summary):
    """Compare observed CPU pulse windows to provisional model callbacks.

    No raw command, payload, program bytes, or invented completion is exported.
    The next E806 write closes the CPU observation window; a callback in the
    following interval is counted as ambiguous rather than assigned.
    """
    requests=[]
    pulse=None
    select=None
    command=None
    for i,e in enumerate(events):
        if e.width!=2:
            continue
        if e.address==0xe806:
            command=e.value
        elif e.address==0xef3a:
            select=e.value&1
        elif e.address==0xf1b2:
            bit=e.value&1
            if e.rw=="W" and pulse==0 and bit==1 and select==1:
                state=("unknown" if command is None else "zero" if command==0 else
                       "completion_bit_set" if command&0x8000 else "nonzero_clear")
                requests.append((i,e.ns,state))
            pulse=bit
    groups=Counter()
    total=Counter()
    bounds={}
    records=[]
    transitions=model_summary.get("model_transitions",[])
    for number,(index,ns,state) in enumerate(requests):
        next_index=requests[number+1][0] if number+1<len(requests) else len(events)
        # Avoid attributing a subsequent command to this request.
        stop_index=next((i for i in range(index+1,next_index)
                         if events[i].address==0xe806 and events[i].rw=="W"),next_index)
        next_ns=events[next_index].ns if next_index<len(events) else None
        stop_ns=events[stop_index].ns if stop_index<len(events) else None
        busy_reads=clear_reads=done_reads=command_reads=0
        first_busy=None
        clear_after_busy=None
        first_done=None
        for e in events[index+1:stop_index]:
            if e.width!=2 or e.rw!="R":continue
            if e.address==0xef3e:
                if e.value&1:
                    busy_reads+=1
                    if first_busy is None:first_busy=e.ns
                else:
                    clear_reads+=1
                    if first_busy is not None and clear_after_busy is None:clear_after_busy=e.ns
            elif e.address==0xe806:
                command_reads+=1
                if e.value&0x8000:
                    done_reads+=1
                    if first_done is None:first_done=e.ns
        callbacks=Counter(t["event"] for t in transitions
            if ns<=t["ns"] and (stop_ns is None or t["ns"]<stop_ns))
        ambiguous=sum(1 for t in transitions if stop_ns is not None and
            stop_ns<=t["ns"] and (next_ns is None or t["ns"]<next_ns))
        outcome=("multiple" if callbacks["accept"]>1 or callbacks["unsupported"]>1 or
                 (callbacks["accept"] and callbacks["unsupported"]) else
                 "accepted" if callbacks["accept"] else
                 "unsupported" if callbacks["unsupported"] else "no_callback")
        groups[(state,outcome,bool(busy_reads),bool(clear_after_busy is not None),bool(done_reads))]+=1
        total.update(callbacks)
        total["between_windows"]+=ambiguous
        for label,stamp in (("first_busy",first_busy),("clear_after_busy",clear_after_busy),("first_done_read",first_done)):
            if stamp is not None:
                delta=stamp-ns
                key=(outcome,label)
                last=bounds.setdefault(key,[delta,delta,0])
                last[0]=min(last[0],delta);last[1]=max(last[1],delta);last[2]+=1
        if len(records)<128:
            records.append({"ordinal":number+1,"request_ns":ns,"command_flag_class":state,
                "model_outcome":outcome,"model_completions":callbacks["complete"],
                "ambiguous_callbacks":ambiguous,"busy_reads":busy_reads,"clear_reads":clear_reads,
                "command_reads":command_reads,"completion_bit_reads":done_reads,
                "window_ends_by":"next_command" if stop_index<next_index else
                    ("next_request" if next_index<len(events) else "end")})
    return {"requests":len(requests),"records":records,
        "group_counts":[{"command_flag_class":state,"model_outcome":outcome,
            "busy_observed":busy,"clear_after_busy":clear,"completion_bit_observed":done,"count":n}
            for (state,outcome,busy,clear,done),n in sorted(groups.items())],
        "model_callbacks_in_windows":dict(total),
        "relative_timing_bounds_ns":[{"model_outcome":k[0],"event":k[1],"min":v[0],"max":v[1],"count":v[2]}
            for k,v in sorted(bounds.items())],
        "warning":"Intervals in the emulator only; its provisional responses are not a physical DSP reference."}

IRQ_PATTERN=re.compile(r"egold-itc41 ns=(\d+) event=(ack|pec|gpio-high|register-write) enabled=([01]) pending=([01]) level=(\d+) group=(\d+) pec=([01]) result=(-?\d+)")
ROUTE_PATTERN=re.compile(r"egold-mbox-route ns=(\d+) addr=([0-9a-f]+) off=([0-9a-f]+) width=(\d+) rw=([RW]) ctx=([01]) unspecified=([01])", re.I)
INSN_PATTERN=re.compile(r"egold-mmio-insn pc=([0-9a-fA-F]+) kind=([A-Za-z0-9_]+) mask=(-?\d+)")
IO_ADDRESS_PATTERN=re.compile(r"egold-io-address pc=([0-9a-f]+) addr=([0-9a-f]+) rw=([RW])",re.I)
CC7_PATTERN=re.compile(r"egold-c55-cc7 virtual_ns=(\d+) pc=([0-9a-f]+) code=([0-9a-f]+)",re.I)
DOMINANT_IC={0xff9c:"IC32",0xff60:"IC34",0xff6c:"IC42"}
PATH_HEADER=re.compile(r"egold-b102-path ns=(\d+) snapshot=(\d+) (?:pc|expected_pc)=([0-9a-f]+) entries=(\d+)(?: edges=(\d+))?",re.I)
PATH_ENTRY=re.compile(r"egold-b102-path-entry snapshot=(\d+) index=(\d+) pc=([0-9a-f]+) repeat=(\d+)(?: serial=(\d+))?",re.I)

B102_DECODER=re.compile(r"egold-b102-decoder tb=([0-9a-f]+) pc=([0-9a-f]+) kind=([A-Z]+)(?: cc=(-?\d+) extended=(-?\d+))?",re.I)
B102_EDGE=re.compile(r"egold-b102-edge tb=([0-9a-f]+) pc=([0-9a-f]+) slot=([012]) target=([0-9a-f]+)",re.I)
B102_RUNTIME_EDGE=re.compile(r"egold-b102-runtime-edge snapshot=(\d+) index=(\d+) serial=(\d+) tb=([0-9a-f]+) pc=([0-9a-f]+) slot=([012345]) target=([0-9a-f]+)(?: zpc=([0-9a-f]+) cpc=([0-9a-f]+))?(?: cmp_pc=([0-9a-f]+) cmp_left=([012]) cmp_right=([0-5]))?",re.I)
B102_FLAG_WRITER=re.compile(r"egold-b102-flag-writer tb=([0-9a-f]+) pc=([0-9a-f]+) kind=([a-z0-9_]+) op=(-?\d+) mask=([123])",re.I)
VECTOR_SUMMARY=re.compile(r"egold-vector-summary snapshot=(\d+) total=(\d+) retained=(\d+)",re.I)
VECTOR_WINDOW=re.compile(r"egold-vector-window snapshot=(\d+) index=(\d+) ns=(\d+) serial=(\d+) entries=(\d+) capped=([01])(?: edges=(\d+))?",re.I)
VECTOR_ENTRY=re.compile(r"egold-vector-entry snapshot=(\d+) window=(\d+) index=(\d+) pc=([0-9a-f]+) repeat=(\d+)",re.I)
VECTOR_EDGE=re.compile(r"egold-vector-edge snapshot=(\d+) window=(\d+) index=(\d+) serial=(\d+) tb=([0-9a-f]+) pc=([0-9a-f]+) slot=([012345]) target=([0-9a-f]+) zpc=([0-9a-f]+) cpc=([0-9a-f]+)",re.I)
B102_CALLER_SELECTED=frozenset((0x86b0be,0x86b0c4,0x86b0ca,0x86b0d0,0x86b0d6,0x86b0dc,0x86b0e2,0x86b0e8,0x86b0ee,0x86b0f6,0x86b0fe,0x86b106,0x86b10e,0x86b116,0x86b11e,0xdc9152,0xdc915e,0x86b202,0xdc9166,0xdc91c0,0x86b06c,0x91f53a,0x91f548,0x973fcc,0x973fce,0x91f554,0x91f556,0x91f558))
B102_SELECTED=B102_CALLER_SELECTED | frozenset((0x91ef82,0x91ef8a,0x91ef92,0x91ef9a,0x91efa2,0x91f506,0x977b1c,0x977b1e,0x977b2a,0x977b2e,0x91f55a,0xdc91c4,0xdc9376,0xdc938a,0xdc9e62,0xdc9e66,0xdc9e6c,0xdc9e74,0x86b282,0x86b28c,0x86b2be))
B102_KINDS=frozenset(("JB","JNB","JBC","JNBS","JMPR","JMPA","JMPS","JMPI","CALLA","CALLR","CALLS","CALLI","PCALL","TRAP","RET","RETS","RETP","RETI"))

def associate_path_edges(entries, edges, decoders):
    """Match observed consecutive TB entries with translated candidate edges.

    This is not a retired branch trace or proof of absence of an intervening
    interrupt. Multiple translation variants remain explicitly ambiguous.
    """
    result=[]
    for (_,src,_),(_,dst,_) in zip(entries,entries[1:]):
        direct=sorted((pc,slot) for tb,pc,slot,target in edges if tb==src and slot in (0,1) and target==dst)
        indirect=sorted(pc for tb,pc,slot,_ in edges if tb==src and slot==2)
        if direct:
            candidates=[{"instruction_pc":hex(pc),"slot":slot,
                         "decoder_kinds":sorted(decoders.get((src,pc),set()))}
                        for pc,slot in direct]
            outcome="unique_direct_match" if len(direct)==1 and not indirect else "ambiguous_direct"
        elif indirect:
            candidates=[{"instruction_pc":hex(pc),"decoder_kinds":sorted(decoders.get((src,pc),set()))}
                        for pc in indirect]
            outcome="indirect_candidate"
        else:
            candidates=[];outcome="unclassified"
        result.append({"from_tb":hex(src),"next_tb":hex(dst),"association":outcome,
                       "candidates":candidates[:8],"candidate_count":len(candidates)})
    return result

def associate_runtime_edges(record, decoders, conditions, flag_writers=None, entries=None):
    flag_writers=flag_writers or {}
    """Match actual selected exit helper by exact TB serial and next entry."""
    if entries is None:entries=record["entries"][-16:]
    serials=record["entry_serials"]
    edges=record["edge_records"]
    if record["expected_edges"] is None:
        return None,[]
    complete=(len(edges)==record["expected_edges"] and
              [e[0] for e in edges]==list(range(len(edges))))
    result=[]
    if not complete:return False,result
    for (i,src,_),(j,dst,next_repeat) in zip(entries,entries[1:]):
        serial,next_serial=serials.get(i),serials.get(j)
        candidates=[e for e in edges if e[1]==serial and e[2]==src]
        row={"from_tb":hex(src),"next_tb":hex(dst),"candidate_count":len(candidates)}
        if serial is None or next_serial is None or next_serial-next_repeat+1!=serial+1:
            row["association"]="serial_gap"
        elif len(candidates)!=1:
            row["association"]="missing" if not candidates else "ambiguous"
        else:
            _,_,_,pc,slot,target=candidates[0]
            row.update({"association":"executed_match" if target==dst else "target_mismatch",
                        "instruction_pc":hex(pc),"slot":slot,"target":hex(target),
                        "decoder_kinds":sorted(decoders.get((src,pc),set())),
                        "condition_selectors":[{"kind":kind,"cc":cc,"extended":ext}
                            for kind,cc,ext in sorted(conditions.get((src,pc),set()))]})
            flags=record.get("edge_flags",{}).get(candidates[0][0])
            cmp=record.get("edge_cmp",{}).get(candidates[0][0])
            if flags is not None:
                row["same_tb_flag_writers"]={}
                for name,writer,mask in zip(("Z","C"),flags,(1,2)):
                    sources=sorted({(kind,op) for kind,op,bits in flag_writers.get((src,writer),set()) if bits&mask})
                    row["same_tb_flag_writers"][name]={"pc":hex(writer) if writer else None,
                        "categories":[{"kind":kind,"alu_op":op if op>=0 else None,"alu_name":("ADD","ADDC","SUB","SUBC","CMP","XOR","AND","OR")[op] if 0<=op<8 else None} for kind,op in sources]}
            if (cmp and flags and cmp[0] and cmp[0] in flags and target==dst and
                any(op==4 and kind.startswith("ALU_") for kind,op,_ in flag_writers.get((src,cmp[0]),set()))):
                row["compare_source"]={"pc":hex(cmp[0]),"left":("unknown","general_register","short_sfr")[cmp[1]],
                    "right":("unknown","immediate","internal_ram_address","xbus_ram_region","selected_mmio_address","other_memory_address")[cmp[2]]}
        result.append(row)
    return complete,result

def associate_caller_edges(record, decoders, conditions, flag_writers):
    """Exact selected exits before final IC41, separate from resumed path."""
    entries=record["entries"]
    vector_indices=[i for i,(_,pc,_) in enumerate(entries) if pc==0xa4]
    if not vector_indices:return {"complete":False,"edges":[]}
    # Include vector entry to expose the asynchronous final boundary, without
    # claiming it is a normal direct branch destination.
    prefix=entries[:vector_indices[-1]+1]
    complete,rows=associate_runtime_edges(record,decoders,conditions,flag_writers,prefix)
    selected=[r for r in rows if int(r["from_tb"],16) in B102_CALLER_SELECTED]
    for r in selected:
        if r["next_tb"]=="0xa4":
            r["asynchronous_vector_boundary"]=True
    # A matching far-call instruction and observed target, plus its eventual
    # resumed PC, can establish a concrete call site; no full stack inferred.
    return {"complete":complete,"edges":selected}

def compare_linked_operand(probe, records, earlier, final):
    """Only export equality and exact observed store metadata for matched TBs."""
    if len(records)!=1:return None
    width,equal,os,om,op,ot,ows,ns,nm,np,nt,nws=records[0]
    if not any(pc==probe and serial==os and repeat==1 for _,pc,repeat,serial in earlier):return None
    if not any(pc==probe and serial==ns and repeat==1 for _,pc,repeat,serial in final):return None
    def src(mask,pc,tb,ws,serial):
        matched=mask==(1<<width)-1 and pc and tb and 0<ws<=serial
        return {"observed_store_bytes":mask.bit_count(),"single_observed_writer":bool(matched),
                "writer_pc":hex(pc) if matched else None,"writer_tb":hex(tb) if matched else None,
                "writer_distance":serial-ws if matched else None}
    return {"pc":hex(probe),"width":width,"serial_linked":True,"equal":bool(equal),
            "earlier_source":src(om,op,ot,ows,os),"final_source":src(nm,np,nt,nws,ns),
            "note":"Actual compared GPR backing equality only; no guest values."}

def compare_paired_first_call(earlier, final, earlier_edges, final_edges):
    """Compare unique, serial-linked first-call windows before the decisions."""
    def extract(rows):
        starts=[i for i,r in enumerate(rows) if r[1]==0x86b0be]
        ends=[i for i,r in enumerate(rows) if r[1]==0xdc9166]
        if len(starts)!=1 or len(ends)!=1 or starts[0]>=ends[0]:return None
        part=rows[starts[0]:ends[0]+1]
        if part[0][2]!=1 or part[-1][2]!=1:return None
        if any(not r[3] or r[2]<1 for r in part):return None
        if any(b[0]!=a[0]+1 or b[3]-b[2]+1!=a[3]+1 for a,b in zip(part,part[1:])):return None
        return part
    old,new=extract(earlier),extract(final)
    if old is None or new is None:return {"serial_linked":False}
    common=0
    while common<min(len(old),len(new)) and old[common][1:3]==new[common][1:3]:common+=1
    result={"serial_linked":True,"earlier_entries":len(old),"final_entries":len(new),
            "common_prefix_entries":common,"same_path":common==len(old)==len(new)}
    if not result["same_path"]:
        def branch(rows,edges):
            if not (0<common<len(rows)):return None
            src,dst=rows[common-1][1],rows[common][1]
            matches=[r for r in edges if r.get("from_tb")==hex(src) and r.get("next_tb")==hex(dst)
                     and r.get("association")=="executed_match"]
            return matches[0] if len(matches)==1 else None
        result["first_difference"]={"earlier_pc":hex(old[common][1]) if common<len(old) else None,
            "final_pc":hex(new[common][1]) if common<len(new) else None,
            "earlier_exit":branch(old,earlier_edges),"final_exit":branch(new,final_edges)}
    return result

def vector_edge_associations(window, decoders, conditions, flag_writers):
    """Associate selected runtime exits with exact consecutive vector-prefix TBs."""
    edges=window.get("edges",[])
    expected=window.get("expected_edges")
    if expected is None:return None,[]
    complete=(len(edges)==expected and [x[0] for x in edges]==list(range(expected)))
    if not complete:return False,[]
    serial=window["serial"]
    matches=[]
    for (_,src,repeat),(_,dst,_) in zip(window["entries"],window["entries"][1:]):
        end=serial+repeat-1
        if src in (0x91ef82,0x977b2e,0x91f55a):
            candidates=[e for e in edges if e[1]==end and e[2]==src]
            row={"from_tb":hex(src),"next_tb":hex(dst),"candidate_count":len(candidates)}
            if len(candidates)==1:
                _,_,_,pc,slot,target,zpc,cpc=candidates[0]
                row.update({"association":"executed_match" if target==dst else "target_mismatch",
                    "instruction_pc":hex(pc),"slot":slot,
                    "decoder_kinds":sorted(decoders.get((src,pc),set())),
                    "condition_selectors":[{"kind":kind,"cc":cc,"extended":ext}
                        for kind,cc,ext in sorted(conditions.get((src,pc),set()))],
                    "same_tb_flag_writers":{}})
                for name,writer,mask in zip(("Z","C"),(zpc,cpc),(1,2)):
                    categories=sorted({(kind,op) for kind,op,bits in flag_writers.get((src,writer),set()) if bits&mask})
                    row["same_tb_flag_writers"][name]={"pc":hex(writer) if writer else None,
                        "categories":[{"kind":kind,"alu_op":op if op>=0 else None,
                            "alu_name":("ADD","ADDC","SUB","SUBC","CMP","XOR","AND","OR")[op] if 0<=op<8 else None}
                            for kind,op in categories]}
            else:row["association"]="missing" if not candidates else "ambiguous"
            matches.append(row)
        serial=end+1
    return complete,matches

def summarize_vector_windows(record, ack_times, marker, decoders=None, conditions=None, flag_writers=None):
    """Compare bounded executed vector prefixes, not inferred ISR call stacks."""
    meta=record.get("vector_summary")
    if not meta:return None
    total,retained=meta
    windows=record.get("vector_windows",{})
    complete=(len(windows)==retained and list(sorted(windows))==list(range(retained)))
    result={"vector_pc":"0xa4","total_vector_starts":total,"retained":retained,
            "complete":complete,"final_window_linked":False,"comparisons":[]}
    if not complete or not retained:return result
    for w in windows.values():
        entries=w["entries"]
        if (len(entries)!=w["expected"] or [e[0] for e in entries]!=list(range(len(entries)))
                or not entries or entries[0][1]!=0xa4):
            result["complete"]=False
            return result
        candidates=[ns for ns in ack_times if abs(ns-w["ns"])<=100000 and ns<=marker]
        w["ack_ns"]=candidates[0] if len(candidates)==1 else None
    final=windows[retained-1]
    # Link the actual final vector start to the independent 64-TB history.
    path=record["entries"]
    vector_indices=[i for i,pc,_ in path if pc==0xa4 and record["entry_serials"].get(i)==final["serial"]]
    suffix=[(pc,n) for i,pc,n in path if vector_indices and i>=vector_indices[-1]]
    final_prefix=[(pc,n) for _,pc,n in final["entries"]]
    result["final_window_linked"]=bool(vector_indices and suffix==final_prefix and
        not final["capped"] and final_prefix[-1][0]==0xdc9e6c and final["ack_ns"] is not None)
    result["final_entries"]=len(final_prefix)
    result["final_ack_to_marker_ns"]=marker-final["ack_ns"] if final["ack_ns"] is not None else None
    if not result["final_window_linked"]:return result
    result["final_edges_complete"],result["final_selected_edges"]=vector_edge_associations(final,decoders or {},conditions or {},flag_writers or {})
    used_ack={final["ack_ns"]}
    for i in range(retained-2,-1,-1):
        prior=windows[i]
        earlier=[(pc,n) for _,pc,n in prior["entries"]]
        common=0
        while common<min(len(final_prefix),len(earlier)) and earlier[common][0]==final_prefix[common][0]:
            common+=1
        prior_ack=prior["ack_ns"]
        distinct=prior_ack is not None and prior_ack not in used_ack
        if distinct:used_ack.add(prior_ack)
        edge_complete,edge_rows=vector_edge_associations(prior,decoders or {},conditions or {},flag_writers or {})
        result["comparisons"].append({"previous_window_distance":retained-1-i,
            "selected_edges_complete":edge_complete,"selected_edges":edge_rows,
            "ack_linked":distinct,"entries":len(earlier),"capped":prior["capped"],
            "common_pc_prefix":common,
            "repeat_differences":sum(earlier[j][1]!=final_prefix[j][1] for j in range(common)),
            "first_divergence":{"index":common,"previous_pc":hex(earlier[common][0]) if common<len(earlier) else None,
                "final_pc":hex(final_prefix[common][0]) if common<len(final_prefix) else None}
                if common<max(len(earlier),len(final_prefix)) else None})
    return result

GPR_WINDOW_PATTERN=re.compile(r"egold-gpr-window snapshot=(\d+) start_serial=(\d+) phase=(\d+) writes=(\d+) truncated=([01])")
INPUT_ORIGIN_PATTERN=re.compile(r"egold-input-origin snapshot=(\d+) mapping=([0-7]) retained=(\d+) mask=([0-3]) same=([01]) writer_tb=([0-9a-f]+) writer_serial=(\d+)(?: writer_pc=([0-9a-f]+) kind=(\d+) src_kind=([0-3]) src_mask=([0-3]) src_pc=([0-9a-f]+) src_tb=([0-9a-f]+) src_serial=(\d+)(?: hop_kind=(\d+) hop_op=([0-8]) hop_src=([0-3]) hop_mask=([0-3]) hop_region=([0-7]) hop_public=([0-9a-f]+) hop_pc=([0-9a-f]+) hop_tb=([0-9a-f]+) hop_serial=(\d+))?)?")
ORIGIN_CHAIN_PATTERN=re.compile(r"egold-origin-(chain|memory-parent) snapshot=(\d+) depth=(\d+) pc=([0-9a-f]+) serial=(\d+) kind=(\d+) op=([0-8]) src=([0-3]) mask=([0-3]) region=([0-7]) public=([0-9a-f]+) writer_pc=([0-9a-f]+) writer_tb=([0-9a-f]+) writer_serial=(\d+)(?: equal=([012])(?: history=([0-4]) history_stores=(\d+))?)?$")
ORIGIN_EARLY_PATTERN=re.compile(r"egold-origin-early-entry snapshot=(\d+) root_serial=(\d+) index=(\d+) pc=([0-9a-f]+) repeat=(\d+) serial=(\d+)$")
ORIGIN_EARLY_SUMMARY_PATTERN=re.compile(r"egold-origin-early-summary snapshot=(\d+) root_serial=(\d+) entries=(\d+) edges=(\d+) truncated=([01])$")
ORIGIN_EARLY_EDGE_PATTERN=re.compile(r"egold-origin-early-edge snapshot=(\d+) root_serial=(\d+) index=(\d+) serial=(\d+) tb=([0-9a-f]+) pc=([0-9a-f]+) slot=([0-5]) target=([0-9a-f]+) zpc=([0-9a-f]+) cpc=([0-9a-f]+) cmp_pc=([0-9a-f]+) cmp_left=([0-2]) cmp_right=([0-5])$")
DECISION_COMPARE_PATTERN=re.compile(r"egold-decision-compare snapshot=(\d+) root_serial=(\d+)(?: pc=([0-9a-f]+))? width=([12]) equal=([01]) old_serial=(\d+) old_mask=([0-3]) old_writer_pc=([0-9a-f]+) old_writer_tb=([0-9a-f]+) old_writer_serial=(\d+) new_serial=(\d+) new_mask=([0-3]) new_writer_pc=([0-9a-f]+) new_writer_tb=([0-9a-f]+) new_writer_serial=(\d+)$")
FIRST_INPUT_PATTERN=re.compile(r"egold-first-input snapshot=(\d+) pc=([0-9a-f]+) serial=(\d+) width=([12]) region=([1-5]) public_addr=([0-9a-f]+)")
GPR_SOURCE_PATTERN=re.compile(r"egold-gpr-source snapshot=(\d+) pc=([0-9a-f]+) serial=(\d+) phase=(\d+) width=([12]) mask=([0-3]) writer_pc=([0-9a-f]+) writer_phase=(\d+)")

def summarize_gpr_window(record, window, sources, first_input=None, input_origin=None, origin_chain=(), origin_parents=(), origin_early=None, origin_early_associations=None):
    """Selected actual translated GPR stores only, not complete memory provenance."""
    if not window:return None
    start,phase,writes,truncated=window
    serials=record["entry_serials"]
    starts=[serials.get(i) for i,pc,n in record["entries"] if pc==0xdc9152 and n==1]
    linked=(phase==7 and not truncated and start in starts and 2<=len(sources)<=4 and {0xdc9168,0xdc91d4}.issubset({r[0] for r in sources}))
    rows=[]
    for pc,serial,stage,width,mask,writer,writer_phase in sources:
        expected_tb,expected_stage={0xdc9166:(0xdc9166,3),0xdc9168:(0xdc9166,3),0xdc91d4:(0xdc91c4,7)}.get(pc,(0x86b0be,2) if 0x86b0be<=pc<0x86b0c4 else (0,0))
        matches=[i for i,tb,n in record["entries"] if tb==expected_tb and n==1 and serials.get(i)==serial]
        source_link=bool(linked and len(matches)==1 and stage==expected_stage)
        full=source_link and mask==(1<<width)-1 and bool(writer) and 1<=writer_phase<=stage
        rows.append({"compare_pc":hex(pc),"probe_kind":"move_source" if pc==0xdc9166 else "first_call_compare" if 0x86b0be<=pc<0x86b0c4 else "compare","serial_linked":source_link,"width":width,
            "observed_store_bytes":mask.bit_count(),"single_observed_writer":full,
            "writer_pc":hex(writer) if full else None,
            "writer_phase":("unknown","before_first_call","first_call","between_calls","second_call",
                "interrupt_handler","after_reti","resumed_caller")[writer_phase] if full else None})
    input_row=None
    if first_input:
        pc,serial,width,region,addr=first_input
        input_linked=bool(linked and pc==0xdc915e and any(tb==pc and n==1 and serials.get(i)==serial for i,tb,n in record["entries"]))
        input_row={"pc":hex(pc),"serial_linked":input_linked,"width":width,
            "region":("unknown","internal_ram","xbus_ram","selected_public_mmio","sfr_window","other_memory")[region],
            "public_mmio_address":hex(addr) if region==3 and addr else None}
    origin_row=None
    if input_origin and input_row and input_row["serial_linked"]:
        mapping,retained,mask,same,tb,writer_serial,*tag=input_origin
        source_serial=first_input[1]
        writer_ok=bool(same and mask==(1<<first_input[2])-1 and tb and 0<writer_serial<=source_serial)
        origin_row={"mapping":("unknown_or_split","core_iram","soc_local_sram","xbus_ram","readonly_rom","rom_device_direct","other_ram","io_or_unassigned")[mapping],
            "retained_data_stores":retained,"observed_store_bytes":mask.bit_count(),
            "single_same_address_store":writer_ok,
            "writer_tb":hex(tb) if writer_ok else None,
            "writer_tb_distance":source_serial-writer_serial if writer_ok else None,
            "writer_tb_in_path":bool(writer_ok and any(pc==tb and record["entry_serials"].get(i)==writer_serial for i,pc,n in record["entries"])),
            "warning":"Ordinary translated memory stores at same effective address only; aliases and other writers not covered."}
        if writer_ok and tb==0x9219b2 and len(tag) in (7,16):
            writer_pc,kind,src_kind,src_mask,src_pc,src_tb,src_serial,*hop=tag
            kinds=("unknown","MOV_mr","MOV_indr","MOV_dispr","MOV_predec","MOV_ii","MOV_posti","MOV_ipost",
                "MOV_imem","MOV_memi","MOVBX_mr","ALU_mr","PUSH","CALLS","CALLA","CALLR","CALLI",
                "PCALL","BSET","BCLR","BFLDL","BFLDH","MOV_rr","MOV_rd","MOV_ri",
                "MOV_rm","MOV_rind","MOV_rpost","MOV_rdisp","MOVBX_rr","MOVBX_rm","ALU_rd","ALU_ri","ALU_rr",
                "ALU_rm","ALU_rind","ALU_rpost","POP","SHL_i","SHR_i","ASHR_i","ROL_i","ROR_i","SHL_r","SHR_r","ASHR_r","ROL_r","ROR_r","NEG","NEGB","CPL","CPLB","PRIOR","CMPX_i","CMPX_w","CMPX_m","MUL","MULU","DIV","DIVU","DIVL","DIVLU","BCMP","BMOV","BMOVN","BOR","BAND","BXOR","SCXT_ri","SCXT_rm","JB","JNB","JBC","JNBS","JMPR","JMPA","JMPS","JMPI","TRAP","RET","RETS","RETP","RETI","MAC_reg","MAC_mem","MAC_idx","COMOV","COSTORE_reg","COSTORE_mem","NOP","ATOMIC","EXTR","EXT_i","EXT_r","IDLE","PWRDN","DISWDT","SRVWDT","EINIT","SRST")
            if writer_pc and writer_pc>=tb and 0<=kind<len(kinds):
                origin_row["writer_instruction"]={"pc":hex(writer_pc),"kind":kinds[kind],
                    "source_kind":("unknown","gpr_backing","memory_address","short_sfr")[src_kind],
                    "source_observed_store_bytes":src_mask.bit_count()}
                if src_kind in (1,2) and src_tb and src_mask and 0<src_serial<=writer_serial:
                    origin_row["writer_instruction"].update({"source_writer_pc":hex(src_pc) if src_pc else None,
                        "source_writer_tb":hex(src_tb),"source_writer_tb_distance":writer_serial-src_serial,
                        "source_writer_tb_in_path":any(pc==src_tb and record["entry_serials"].get(i)==src_serial for i,pc,n in record["entries"])})
                    if src_pc==0x9219f4 and src_tb==0x9219b2 and len(hop)==9:
                        hk,ho,hs,hm,hr,hpub,hpc,htb,hserial=hop
                        if 0<hk<len(kinds):
                            h={"pc":hex(src_pc),"kind":kinds[hk],
                                "alu_op":("ADD","ADDC","SUB","SUBC","CMP","XOR","AND","OR")[ho-1] if ho else None,
                                "operand_kind":("unknown","gpr_backing","memory_address","short_sfr")[hs],
                                "operand_observed_store_bytes":hm.bit_count(),
                                "warning":"Selected operand only; ALU may combine additional inputs." if ho else "Observed source of the selected transfer only."}
                            if kinds[hk] in ("MOV_rd","MOV_ri"):h["operand_kind"]="immediate"
                            if hs==2:
                                h["operand_mapping"]=("unknown_or_split","core_iram","soc_local_sram","xbus_ram","readonly_rom","rom_device_direct","other_ram","io_or_unassigned")[hr]
                                h["public_mmio_address"]=hex(hpub) if hpub else None
                            elif hs==3:
                                h["public_mmio_address"]=hex(hpub) if hpub else None
                            if hs in (1,2) and htb and hm and 0<hserial<=src_serial:
                                h.update({"operand_writer_pc":hex(hpc) if hpc else None,
                                          "operand_writer_tb":hex(htb),"operand_writer_distance":src_serial-hserial})
                            origin_row["writer_instruction"]["source_instruction"]=h
                # Link the same-TB chain to the exact source store, not values.
                if src_pc and src_tb==tb and src_serial==writer_serial and origin_row["writer_tb_in_path"]:
                    chain=[]
                    expected=src_pc
                    for depth,pc,serial,hk,ho,hs,hm,hr,hpub,hpc,htb,hserial,*checks in origin_chain:
                        if depth!=len(chain) or pc!=expected or serial!=src_serial or not 0<hk<len(kinds):
                            break
                        row={"pc":hex(pc),"kind":kinds[hk],
                             "alu_op":("ADD","ADDC","SUB","SUBC","CMP","XOR","AND","OR")[ho-1] if ho else None,
                             "operand_kind":("unknown","gpr_backing","memory_address","short_sfr")[hs],
                             "operand_observed_store_bytes":hm.bit_count()}
                        if checks and checks[0]:row["operand_matches_observed_store"]=(checks[0]==1)
                        if len(checks)>2 and checks[1]:
                            row["operand_sram_history"]=("not_queried","no_ordinary_store_observed","one_matched_ordinary_store","partial_or_multiple_writers","mapping_out_of_range")[checks[1]]
                            row["sram_history_store_count"]=checks[2]
                        if kinds[hk] in ("MOV_rd","MOV_ri"):row["operand_kind"]="immediate"
                        if hs==2:
                            row["operand_mapping"]=("unknown_or_split","core_iram","soc_local_sram","xbus_ram","readonly_rom","rom_device_direct","other_ram","io_or_unassigned")[hr]
                            row["public_mmio_address"]=hex(hpub) if hpub else None
                        elif hs==3:
                            row["public_mmio_address"]=hex(hpub) if hpub else None
                        if hs in (1,2) and htb and hm and 0<hserial<=serial:
                            row.update({"operand_writer_pc":hex(hpc) if hpc else None,
                                        "operand_writer_tb":hex(htb),"operand_writer_distance":serial-hserial})
                        # The load's matched memory store was selected by
                        # effective address at runtime, not by guessed PC.
                        container=row
                        curpc,curtb,curserial=pc,tb,serial
                        lsrc,lmask,lp,lt,ls=hs,hm,hpc,htb,hserial
                        if hs==2:
                            for _ in range(12):
                                if (lsrc not in (1,2) or not lmask or not lp or not (lt in (0x9219b2,0xdbbfae) or 0x921000<=lt<0x921200 or 0x923000<=lt<0x923800 or 0xdc9e00<=lt<0xdc9f00 or 0x86b200<=lt<0x86b400) or
                                    not 0<ls<=curserial or (ls==curserial and (lt!=curtb or lp>=curpc))):
                                    break
                                parents=[r for r in origin_parents if r[:3]==(depth,lp,ls)]
                                if len(parents)!=1:break
                                _,mp,ms,mk,mo,mks,mm,mr,mpub,mw,mt,mtserial,*parent_checks=parents[0]
                                if not 0<mk<len(kinds):break
                                parent={"pc":hex(mp),"tb":hex(lt),"kind":kinds[mk],
                                        "alu_op":("ADD","ADDC","SUB","SUBC","CMP","XOR","AND","OR")[mo-1] if mo else None,
                                        "source_kind":("unknown","gpr_backing","memory_address","short_sfr")[mks],
                                        "source_observed_store_bytes":mm.bit_count()}
                                if parent_checks and parent_checks[0]:parent["source_matches_observed_store"]=(parent_checks[0]==1)
                                if len(parent_checks)>2 and parent_checks[1]:
                                    parent["source_sram_history"]=("not_queried","no_ordinary_store_observed","one_matched_ordinary_store","partial_or_multiple_writers","mapping_out_of_range")[parent_checks[1]]
                                    parent["sram_history_store_count"]=parent_checks[2]
                                if kinds[mk] in ("MOV_rd","MOV_ri"):parent["source_kind"]="immediate"
                                if mks==2:
                                    parent["source_mapping"]=("unknown_or_split","core_iram","soc_local_sram","xbus_ram","readonly_rom","rom_device_direct","other_ram","io_or_unassigned")[mr]
                                    parent["public_mmio_address"]=hex(mpub) if mpub else None
                                elif mks==3:
                                    parent["public_mmio_address"]=hex(mpub) if mpub else None
                                if mks in (1,2) and mt and mm and 0<mtserial<=ms:
                                    parent.update({"source_writer_pc":hex(mw) if mw else None,
                                                   "source_writer_tb":hex(mt),"source_writer_distance":ms-mtserial})
                                if mp==0x86b2be and lt==0x86b2be and kinds[mk]=="MOV_rd":
                                    early=(origin_early or {}).get(ms,[])
                                    if (early and len(early)<=64 and early[-1][1]==mp and early[-1][3]==ms and
                                        [r[0] for r in early]==list(range(len(early))) and
                                        all(r[2]>0 and 0<r[3]<=ms for r in early) and
                                        all(early[i-1][3]<early[i][3] for i in range(1,len(early)))):
                                        parent["earlier_path"]={"serial_linked":True,"entries":[{"pc":hex(r[1]),"repeat":r[2]} for r in early],
                                            "note":"Bounded executed TB prefix before selected immediate register write, not a full call stack."}
                                        if ms in (origin_early_associations or {}):parent["earlier_path"].update(origin_early_associations[ms])
                                container["memory_parent" if lsrc==2 else "register_parent"]=parent
                                container=parent
                                curpc,curtb,curserial=mp,lt,ms
                                lsrc,lmask,lp,lt,ls=mks,mm,mw,mt,mtserial
                        chain.append(row)
                        if not (hs==1 and hm and htb==tb and hserial==serial and tb<=hpc<pc):break
                        expected=hpc
                    if chain:
                        origin_row["writer_instruction"]["primary_operand_chain"]=chain
                        origin_row["writer_instruction"]["chain_warning"]="Bounded primary-input chain only, other inputs and aliases not covered."



    return {"complete":linked and all(r["serial_linked"] for r in rows) and len({r["compare_pc"] for r in rows})==len(rows),"first_call_input":input_row,"input_origin":origin_row,
        "writes":writes,"truncated":bool(truncated),"sources":rows,
        "warning":"Last observed translated GPR store to the same backing bytes only. Direct memory aliases, PEC and helper writes are not covered; no guest values or host addresses."}

IC41_CONTEXT_PATTERN = re.compile(
    r"egold-ic41-context entry_ns=(\d+) return_ns=(\d+) pc_equal=([01]) "
    r"sp_equal=([01]) cp_equal=([01]) psw_equal=([01]) entry_class=([012]) return_class=([012])")

def summarize_ic41_context(records, ack_times, marker, truncated):
    """Link successful RETI context-equality checks to unique preceding IC41 ACKs."""
    before=[r for r in records if r[0]<=r[1]<=marker]
    counts=Counter(tuple(r[2:6]) for r in before)
    linked=[]
    for ack in sorted(set(t for t in ack_times if t<=marker))[-4:]:
        candidates=[r for r in before if abs(r[0]-ack)<=100000]
        reverse_unique=(len(candidates)==1 and
            sum(abs(candidates[0][0]-a)<=100000 for a in ack_times if a<=marker)==1)
        row={"ack_to_marker_ns":marker-ack,"candidate_count":len(candidates),
             "unique_link":reverse_unique}
        if reverse_unique:
            r=candidates[0]
            row.update({"entry_to_return_ns":r[1]-r[0],
                "return_to_marker_ns":marker-r[1],
                "pc_equal":bool(r[2]),"sp_equal":bool(r[3]),
                "cp_equal":bool(r[4]),"saved_psw_equal":bool(r[5]),
                "entry_class":("other","0x91f55a","0x91f52c")[r[6]],
                "return_class":("other","0x91f55a","0x91f52c")[r[7]]})
        linked.append(row)
    return {"completed_before_marker":len(before),"truncated":truncated,
        "equality_groups":[{"pc_equal":bool(p),"sp_equal":bool(s),"cp_equal":bool(c),
            "saved_psw_equal":bool(w),"count":n} for (p,s,c,w),n in sorted(counts.items())],
        "recent_ack_links":linked,
        "warning":"A task scheduler may intentionally replace the return frame; a difference is not proof of CPU corruption. Equality checks do not establish physical correctness."}

def summarize_provenance(lines, events):
    """IRQ service and decoder metadata; not real-silicon observations."""
    counts=Counter()
    first_last={}
    annotations=Counter()
    routes=Counter()
    route_truncated=False
    seen_pcs={e.pc for e in events}
    ic_sites=Counter()
    ic_streaks={}
    last_ic_site=None
    ic_streak=0
    phase="pre-status"
    b102_ns=[]
    ack_times=[]
    context_records=[]
    context_truncated=False
    gpr_windows={}
    gpr_sources={}
    first_inputs={}
    input_origins={}
    origin_chains={}
    origin_parents={}
    origin_early={}
    origin_early_summaries={}
    origin_early_edges={}
    decision_comparisons={}
    paths={}
    branch_edges=set()
    branch_decoders={}
    branch_conditions={}
    flag_writers={}
    branch_metadata_truncated=False
    truncated=False
    for line in lines:
        gw=GPR_WINDOW_PATTERN.search(line)
        if gw:
            ordinal,start,phase,writes,loss=map(int,gw.groups())
            if 1<=ordinal<=8 and 0<=phase<=7 and writes<=4096:
                gpr_windows[ordinal]=(start,phase,writes,bool(loss))
        dc=DECISION_COMPARE_PATTERN.search(line.strip())
        if dc:
            ordinal,root,probe,width,equal,os,om,op,ot,ows,ns,nm,np,nt,nws=dc.groups()
            probe=int(probe,16) if probe else 0xdc9e62
            ordinal,root,width,equal,os,om,op,ot,ows,ns,nm,np,nt,nws=int(ordinal),int(root),int(width),int(equal),int(os),int(om),int(op,16),int(ot,16),int(ows),int(ns),int(nm),int(np,16),int(nt,16),int(nws)
            if 1<=ordinal<=8 and probe in (0xdc9e62,0x86b0dc) and 0<os<=root<ns and max(op,ot,np,nt)<=0xffffff:
                rows=decision_comparisons.setdefault(ordinal,{}).setdefault(root,{}).setdefault(probe,[])
                if len(rows)<2:rows.append((width,equal,os,om,op,ot,ows,ns,nm,np,nt,nws))
        em=ORIGIN_EARLY_SUMMARY_PATTERN.search(line.strip())
        if em:
            ordinal,root,ent,edges,loss=map(int,em.groups())
            if 1<=ordinal<=8 and 0<ent<=64 and 0<=edges<=64:
                origin_early_summaries.setdefault(ordinal,{})[root]=(ent,edges,bool(loss))
        ee=ORIGIN_EARLY_EDGE_PATTERN.search(line.strip())
        if ee:
            ordinal,root,idx,serial,tb,pc,slot,target,z,c,cmp,left,right=ee.groups()
            ordinal,root,idx,serial,tb,pc,slot,target,z,c,cmp,left,right=int(ordinal),int(root),int(idx),int(serial),int(tb,16),int(pc,16),int(slot),int(target,16),int(z,16),int(c,16),int(cmp,16),int(left),int(right)
            if 1<=ordinal<=8 and 0<=idx<64 and 0<serial<=root and tb in B102_SELECTED and max(pc,target,z,c,cmp)<=0xffffff:
                rows=origin_early_edges.setdefault(ordinal,{}).setdefault(root,[])
                if len(rows)<64:rows.append((idx,serial,tb,pc,slot,target,z,c,cmp,left,right))
        early=ORIGIN_EARLY_PATTERN.search(line.strip())
        if early:
            ordinal,root,idx,pc,repeat,serial=early.groups()
            ordinal,root,idx,pc,repeat,serial=int(ordinal),int(root),int(idx),int(pc,16),int(repeat),int(serial)
            if 1<=ordinal<=8 and 0<=idx<64 and pc<=0xffffff and repeat and 0<serial<=root:
                by_root=origin_early.setdefault(ordinal,{})
                rows=by_root.setdefault(root,[])
                if len(rows)<64:rows.append((idx,pc,repeat,serial))
        oc=ORIGIN_CHAIN_PATTERN.search(line.strip())
        if oc:
            record_kind,ordinal,depth,pc,serial,hk,ho,hs,hm,hr,hpub,hpc,htb,hserial,equality,history,history_stores=oc.groups()
            ordinal,depth,pc,serial,hk,ho,hs,hm,hr,hpub,hpc,htb,hserial=int(ordinal),int(depth),int(pc,16),int(serial),int(hk),int(ho),int(hs),int(hm),int(hr),int(hpub,16),int(hpc,16),int(htb,16),int(hserial)
            if 1<=ordinal<=8 and depth<16 and pc<=0xffffff and hk<=99 and max(hpc,htb)<=0xffffff and (hpub in ADDRESSES or hpub in (0xff9a,0xf052,0xfe6c,0xf16c,0)):
                rows=(origin_chains if record_kind=="chain" else origin_parents).setdefault(ordinal,[])
                if len(rows)<16:rows.append((depth,pc,serial,hk,ho,hs,hm,hr,hpub,hpc,htb,hserial,int(equality or 0),int(history or 0),int(history_stores or 0)))
        oi=INPUT_ORIGIN_PATTERN.search(line)
        if oi:
            ordinal,mapping,retained,mask,same,tb,serial,*tag=oi.groups()
            ordinal,mapping,retained,mask,same,tb,serial=int(ordinal),int(mapping),int(retained),int(mask),int(same),int(tb,16),int(serial)
            if 1<=ordinal<=8 and 0<=retained<=16384 and tb<=0xffffff:
                ext=()
                if all(v is not None for v in tag[:7]):
                    wp,k,sk,sm,sp,st,ss=tag[:7]
                    ext=(int(wp,16),int(k),int(sk),int(sm),int(sp,16),int(st,16),int(ss))
                    if max(ext[0],ext[4],ext[5])>0xffffff or ext[1]>99:ext=()
                    elif all(v is not None for v in tag[7:]):
                        hk,ho,hs,hm,hr,hpub,hpc,htb,hserial=tag[7:]
                        hop=(int(hk),int(ho),int(hs),int(hm),int(hr),int(hpub,16),int(hpc,16),int(htb,16),int(hserial))
                        if hop[0]<=99 and max(hop[6],hop[7])<=0xffffff and (hop[5] in ADDRESSES or hop[5] in (0xff9a,0xf052,0xfe6c,0xf16c,0)):
                            ext+=hop
                input_origins[ordinal]=(mapping,retained,mask,same,tb,serial,*ext)
        fi=FIRST_INPUT_PATTERN.search(line)
        if fi:
            ordinal,pc,serial,width,region,addr=fi.groups()
            ordinal,pc,serial,width,region,addr=int(ordinal),int(pc,16),int(serial),int(width),int(region),int(addr,16)
            if 1<=ordinal<=8 and pc==0xdc915e and (addr in ADDRESSES or addr in (0xff9a,0xf052,0xfe6c,0xf16c) or addr==0):
                first_inputs[ordinal]=(pc,serial,width,region,addr)
        gs=GPR_SOURCE_PATTERN.search(line)
        if gs:
            ordinal,pc,serial,phase,width,mask,writer,writer_phase=gs.groups()
            ordinal,pc,serial,phase,width,mask,writer,writer_phase=int(ordinal),int(pc,16),int(serial),int(phase),int(width),int(mask),int(writer,16),int(writer_phase)
            if 1<=ordinal<=8 and (pc in (0xdc9166,0xdc9168,0xdc91d4) or 0x86b0be<=pc<0x86b0c4) and 0<=phase<=7 and writer<=0xffffff and 0<=writer_phase<=7:
                rows=gpr_sources.setdefault(ordinal,[])
                if len(rows)<5:rows.append((pc,serial,phase,width,mask,writer,writer_phase))
        context=IC41_CONTEXT_PATTERN.search(line)
        if context:
            if len(context_records)<8192:context_records.append(tuple(map(int,context.groups())))
            else:context_truncated=True
        if 'egold-ic41-context truncated' in line:context_truncated=True
        status=CC7_PATTERN.search(line)
        if status:
            phase=status[3].lower()
            if phase=="b102" and int(status[2],16)==0xdc9e6c:b102_ns.append(int(status[1]))
            last_ic_site=None
            ic_streak=0
        header=PATH_HEADER.search(line)
        if header:
            ns,ordinal,pc,entries,expected_edges=header.groups()
            if int(pc,16)==0xdc9e6c and 1<=int(ordinal)<=8 and 0<=int(entries)<=128:
                paths[int(ordinal)]={"ns":int(ns),"expected_entries":int(entries),"entries":[],
                    "entry_serials":{},"expected_edges":int(expected_edges) if expected_edges is not None else None,"edge_records":[],"edge_flags":{},"edge_cmp":{}}
        entry=PATH_ENTRY.search(line)
        if entry:
            ordinal,index,pc,repeat,serial=entry.groups()
            record=paths.get(int(ordinal))
            if record is not None and int(index)<128 and int(pc,16)<=0xffffff and 0<int(repeat)<=0xffffffff:
                if len(record["entries"])<128:
                    record["entries"].append((int(index),int(pc,16),int(repeat)))
                    if serial is not None:record["entry_serials"][int(index)]=int(serial)
        rt=B102_RUNTIME_EDGE.search(line)
        if rt:
            ordinal,index,serial,tb,pc,slot,target,zpc,cpc,cmppc,cmpleft,cmpright=rt.groups()
            record=paths.get(int(ordinal))
            tb,pc,slot,target=int(tb,16),int(pc,16),int(slot),int(target,16)
            if record is not None and tb in B102_SELECTED and pc<=0xffffff and target<=0xffffff and int(index)<64 and len(record["edge_records"])<64:
                record["edge_records"].append((int(index),int(serial),tb,pc,slot,target))
                if zpc is not None and int(zpc,16)<=0xffffff and int(cpc,16)<=0xffffff:
                    record["edge_flags"][int(index)]=(int(zpc,16),int(cpc,16))
                if cmppc is not None and int(cmppc,16) in (0x91ef8e,0x91ef96,0x91ef9e,0x91efb4,0xdc91d4,0xdc9382,0xdc9e62,0xdc9e66,0x86b0dc):
                    record["edge_cmp"][int(index)]=(int(cmppc,16),int(cmpleft),int(cmpright))
        fw=B102_FLAG_WRITER.search(line)
        if fw:
            tb,pc,kind,op,mask=fw.groups()
            tb,pc,op,mask=int(tb,16),int(pc,16),int(op),int(mask)
            if tb in B102_SELECTED and tb<=pc<=0xffffff and -1<=op<=15:
                flag_writers.setdefault((tb,pc),set()).add((kind,op,mask))
        vs=VECTOR_SUMMARY.search(line)
        if vs:
            ordinal,total,retained=map(int,vs.groups())
            if ordinal in paths and 0<=retained<=4 and total>=retained:
                paths[ordinal]["vector_summary"]=(total,retained)
                paths[ordinal]["vector_windows"]={}
        vw=VECTOR_WINDOW.search(line)
        if vw:
            ordinal,index,ns,serial,expected,capped,expected_edges=vw.groups()
            ordinal,index,ns,serial,expected,capped=map(int,(ordinal,index,ns,serial,expected,capped))
            record=paths.get(ordinal)
            if record and "vector_windows" in record and index<4 and 0<expected<=48:
                record["vector_windows"][index]={"ns":ns,"serial":serial,"expected":expected,"capped":bool(capped),"entries":[],
                    "expected_edges":int(expected_edges) if expected_edges is not None else None,"edges":[]}
        ve=VECTOR_ENTRY.search(line)
        if ve:
            ordinal,index,k,pc,repeat=ve.groups()
            record=paths.get(int(ordinal),{})
            w=record.get("vector_windows",{}).get(int(index))
            if w and len(w["entries"])<48 and int(k)<48 and int(pc,16)<=0xffffff and 0<int(repeat)<=0xffffffff:
                w["entries"].append((int(k),int(pc,16),int(repeat)))
        vx=VECTOR_EDGE.search(line)
        if vx:
            ordinal,index,k,serial,tb,pc,slot,target,zpc,cpc=vx.groups()
            record=paths.get(int(ordinal),{})
            w=record.get("vector_windows",{}).get(int(index))
            tb,pc,target,zpc,cpc=map(lambda x:int(x,16),(tb,pc,target,zpc,cpc))
            if w and len(w["edges"])<8 and int(k)<8 and tb in (0x91ef82,0x977b2e,0x91f55a) and max(pc,target,zpc,cpc)<=0xffffff:
                w["edges"].append((int(k),int(serial),tb,pc,int(slot),target,zpc,cpc))
        if "egold-b102-flow truncated" in line:
            branch_metadata_truncated=True
        decoder=B102_DECODER.search(line)
        if decoder:
            tb,pc,kind,cc,extended=decoder.groups()
            tb,pc,kind=int(tb,16),int(pc,16),kind.upper()
            if tb in B102_SELECTED and pc<=0xffffff and kind in B102_KINDS:
                branch_decoders.setdefault((tb,pc),set()).add(kind)
                if cc is not None and -1<=int(cc)<=15 and -1<=int(extended)<=1:
                    branch_conditions.setdefault((tb,pc),set()).add((kind,int(cc),int(extended)))
        edge=B102_EDGE.search(line)
        if edge:
            tb,pc,slot,dst=edge.groups()
            tb,pc,slot,dst=int(tb,16),int(pc,16),int(slot),int(dst,16)
            if tb in B102_SELECTED and pc<=0xffffff and dst<=0xffffff and (slot!=2 or dst==0):
                if len(branch_edges)>=2048:branch_metadata_truncated=True
                else:branch_edges.add((tb,pc,slot,dst))
        io=IO_ADDRESS_PATTERN.search(line)
        if io:
            pc,address,rw=io.groups()
            addr=int(address,16)
            if addr in DOMINANT_IC:
                key=(phase,DOMINANT_IC[addr],hex(int(pc,16)),rw.upper())
                ic_sites[key]+=1
                ic_streak=ic_streak+1 if key==last_ic_site else 1
                ic_streaks[key]=max(ic_streaks.get(key,0),ic_streak)
                last_ic_site=key
            else:
                last_ic_site=None
                ic_streak=0
        if "egold-itc41 truncated" in line:
            truncated=True
        if "egold-mbox-route truncated" in line:
            route_truncated=True
        m=ROUTE_PATTERN.search(line)
        if m:
            ns,addr,off,width,rw,ctx,unspecified=m.groups()
            addr,off,width=int(addr,16),int(off,16),int(width)
            if off in range(8) and width in (1,2):
                routes[(addr,off,width,rw.upper(),int(ctx),int(unspecified))]+=1
        m=IRQ_PATTERN.search(line)
        if m:
            ns,ev,en,pending,level,group,pec,result=m.groups()
            if ev=='ack' and len(ack_times)<32768:ack_times.append(int(ns))
            key=(ev,int(en),int(pending),int(level),int(group),int(pec),int(result))
            counts[key]+=1
            bounds=first_last.setdefault(key,[int(ns),int(ns)])
            bounds[1]=int(ns)
        m=INSN_PATTERN.search(line)
        if m:
            pc,kind,mask=m.groups()
            pc,mask=int(pc,16),int(mask)
            if pc in (0x9775da,0x9775de,0x973fcc) and pc in seen_pcs and -1<=mask<=65535:
                annotations[(pc,kind,mask)]+=1
    linked=[]
    for marker in b102_ns:
        candidates=[(record["ns"],ordinal,record) for ordinal,record in paths.items()
            if abs(marker-record["ns"])<=100000]
        if not candidates:continue
        _,ordinal,record=min(candidates,key=lambda row:abs(row[0]-marker))
        entries=record["entries"]
        complete=(len(entries)==record["expected_entries"] and
                  [i for i,_,_ in entries]==list(range(len(entries))))
        runtime_complete,runtime_assoc=associate_runtime_edges(record,branch_decoders,branch_conditions,flag_writers) if complete else (False,[])
        earlier_associations={}
        for root,meta in origin_early_summaries.get(ordinal,{}).items():
            early=origin_early.get(ordinal,{}).get(root,[])
            edges=origin_early_edges.get(ordinal,{}).get(root,[])
            ent,expected,loss=meta
            if loss or len(early)!=ent or len(edges)!=expected:continue
            local={"entries":[(idx,pc,repeat) for idx,pc,repeat,serial in early],
                   "entry_serials":{idx:serial for idx,pc,repeat,serial in early},
                   "edge_records":[r[:6] for r in edges],"expected_edges":expected,
                   "edge_flags":{r[0]:(r[6],r[7]) for r in edges},
                   "edge_cmp":{r[0]:(r[8],r[9],r[10]) for r in edges}}
            ec,assoc=associate_runtime_edges(local,branch_decoders,branch_conditions,flag_writers,local["entries"])
            earlier_associations[root]={"runtime_edges_complete":ec,"selected_edges":[r for r in assoc if int(r["from_tb"],16) in B102_SELECTED]}
            decisions=decision_comparisons.get(ordinal,{}).get(root,{})
            final_rows=[(idx,pc,repeat,record["entry_serials"].get(idx)) for idx,pc,repeat in entries]
            _,final_caller=associate_runtime_edges(record,branch_decoders,branch_conditions,flag_writers,entries)
            earlier_associations[root]["paired_first_call"]=compare_paired_first_call(
                early,final_rows,assoc,final_caller)
            for probe,records in decisions.items():
                summary=compare_linked_operand(probe,records,early,final_rows)
                if summary is not None:
                    key="decision_operand_comparison" if probe==0xdc9e62 else "first_divergent_operand"
                    earlier_associations[root][key]=summary

        linked.append({"snapshot":ordinal,"before_cc7_ns":marker-record["ns"],"relative_to_cc7_ns":record["ns"]-marker,
            "complete":complete,"entries":len(entries),"distinct_pcs":len({pc for _,pc,_ in entries}),
            "prior_blocks":[{"pc":hex(pc),"consecutive_tb_entries":n} for _,pc,n in entries[:-16]] if complete else [],
            "last_blocks":[{"pc":hex(pc),"consecutive_tb_entries":n} for _,pc,n in entries[-16:]] if complete else [],
            "edge_associations":associate_path_edges(entries[-16:],branch_edges,branch_decoders) if complete else [],
            "runtime_edges_complete":runtime_complete,"runtime_associations":runtime_assoc,
            "caller_associations":associate_caller_edges(record,branch_decoders,branch_conditions,flag_writers) if complete else None,
            "vector_prefix_comparison":summarize_vector_windows(record,ack_times,marker,branch_decoders,branch_conditions,flag_writers) if complete else None,
            "ic41_context":summarize_ic41_context(context_records,ack_times,marker,context_truncated),
            "gpr_provenance":summarize_gpr_window(record,gpr_windows.get(ordinal),gpr_sources.get(ordinal,[]),first_inputs.get(ordinal),input_origins.get(ordinal),origin_chains.get(ordinal,[]),origin_parents.get(ordinal,[]),origin_early.get(ordinal,{}),earlier_associations)})
    return {"source":"emulated ITC callbacks; decoder categories paired with observed CPU MMIO PCs",
            "b102_path":{"source":"bounded executed translation-block history linked to observed CC7 marker; not stack trace or instruction bytes",
                "snapshots":len(paths),"b102_markers":len(b102_ns),"linked":linked,
                "translated_edge_count":len(branch_edges),"decoder_site_count":len(branch_decoders),
                "translation_metadata_truncated":branch_metadata_truncated,
                "flag_writer_sites":len(flag_writers),
                "flag_warning":"Same-TB executed setter PCs only. Zero means no observed setter in that TB, not proof of unchanged flags; metadata can be ambiguous. No flag or operand values.",
                "edge_warning":"Translated candidates matched to consecutive executed TB entries; not a retired branch trace."},
            "truncated":truncated,
            "mailbox_routes":{"events":sum(routes.values()),"truncated":route_truncated,
                "routes":[{"address":hex(addr),"offset":off,"width":width,"rw":rw,
                    "cpu_context":ctx,"attrs_unspecified":unspec,"count":n}
                    for (addr,off,width,rw,ctx,unspec),n in sorted(routes.items())],
                "warning":"Context absent does not prove debugger access; this is the MemoryRegion route, not a physical trace."},
            "dominant_ic_sites":{"source":"existing selected hardware address marker; not complete CPU instruction trace",
                "sites":[{"phase":phase,"register":reg,"pc":pc,"rw":rw,"count":n,"max_consecutive_hardware_markers":ic_streaks[(phase,reg,pc,rw)]} for (phase,reg,pc,rw),n in ic_sites.most_common(64)],"site_count":len(ic_sites)},
            "ic41_service":[{"event":e,"enabled":en,"pending":p,"level":l,"group":g,
                "pec":pec,"result":res,"count":n,"first_ns":first_last[k][0],"last_ns":first_last[k][1]}
                for k,n in sorted(counts.items()) for (e,en,p,l,g,pec,res) in (k,)],
            "translated_categories":[{"pc":hex(pc),"kind":kind,"encoded_mask":None if mask<0 else mask,
                "translations":n} for (pc,kind,mask),n in sorted(annotations.items())],
            "warning":"Translation count is not instruction count; only metadata for selected observed PCs."}

def compare(reference, candidate):
    # Same firmware and equivalent stimulus are required for PC comparison.
    # Ignore raw values/timestamps and consecutive duplicate accesses; report
    # first sequence divergence, not an assertion of its cause.
    def sequence(events):
        a=[]
        for e in events:
            k=(hex(e.pc),hex(e.address),e.width,e.rw)
            if not a or a[-1]!=k:
                a.append(k)
        return a
    a,b=sequence(reference),sequence(candidate)
    n=0
    while n<min(len(a),len(b)) and a[n]==b[n]:
        n+=1
    return {"equal_prefix":n,"reference_steps":len(a),"candidate_steps":len(b),
            "reference_next":a[n] if n<len(a) else None,
            "candidate_next":b[n] if n<len(b) else None,
            "warning":"Valid only for same image, hardware revision, stimulus and capture coverage. Divergence is not causation."}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trace",type=Path)
    ap.add_argument("--reference",type=Path,help="Matching real-device trace, normalized to the same local format")
    ap.add_argument("--source",choices=("emulator","physical","synthetic"),default="emulator")
    ap.add_argument("--report",type=Path)
    args=ap.parse_args()
    with args.trace.open(encoding="utf-8",errors="replace") as f:
        events,dropped=parse(f)
    out=summary(events,dropped,args.source)
    if args.source=='emulator':
        with args.trace.open(encoding='utf-8',errors='replace') as f:
            out['model_events']=summarize_model(f)
        out['transactions']=summarize_transactions(events,out['model_events'])
        with args.trace.open(encoding='utf-8',errors='replace') as f:
            out['provenance']=summarize_provenance(f,events)
        with args.trace.open(encoding='utf-8',errors='replace') as f:
            out['xbus_ram']=summarize_xbus_ram(f,events)
    if args.reference:
        with args.reference.open(encoding="utf-8",errors="replace") as f:
            ref,loss=parse(f)
        if not ref or not events or loss or dropped:
            raise SystemExit("Comparison unavailable: empty or truncated capture")
        out["comparison"]=compare(ref,events)
    s=json.dumps(out,indent=2)
    if args.report:
        args.report.write_text(s+"\n",encoding="utf-8")
    else:
        print(s)

if __name__=="__main__":
    main()
