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
 
IRQ_PATTERN=re.compile(r"egold-itc41 ns=(\d+) event=(ack|pec|gpio-high|register-write) enabled=([01]) pending=([01]) level=(\d+) group=(\d+) pec=([01]) result=(-?\d+)")
ROUTE_PATTERN=re.compile(r"egold-mbox-route ns=(\d+) addr=([0-9a-f]+) off=([0-9a-f]+) width=(\d+) rw=([RW]) ctx=([01]) unspecified=([01])", re.I)
INSN_PATTERN=re.compile(r"egold-mmio-insn pc=([0-9a-fA-F]+) kind=([A-Za-z0-9_]+) mask=(-?\d+)")
def summarize_provenance(lines, events):
    """IRQ service and decoder metadata; not real-silicon observations."""
    counts=Counter()
    first_last={}
    annotations=Counter()
    routes=Counter()
    route_truncated=False
    seen_pcs={e.pc for e in events}
    truncated=False
    for line in lines:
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
    return {"source":"emulated ITC callbacks; decoder categories paired with observed CPU MMIO PCs",
            "truncated":truncated,
            "mailbox_routes":{"events":sum(routes.values()),"truncated":route_truncated,
                "routes":[{"address":hex(addr),"offset":off,"width":width,"rw":rw,
                    "cpu_context":ctx,"attrs_unspecified":unspec,"count":n}
                    for (addr,off,width,rw,ctx,unspec),n in sorted(routes.items())],
                "warning":"Context absent does not prove debugger access; this is the MemoryRegion route, not a physical trace."},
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
        with args.trace.open(encoding='utf-8',errors='replace') as f:
            out['provenance']=summarize_provenance(f,events)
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
