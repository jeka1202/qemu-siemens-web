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

ADDRESSES = frozenset((0xe806, 0xef3a, 0xef3e, 0xf1b2, 0xffd8, 0xf1d4))
STATUS_BITS = {0xe806: 0x8000, 0xef3a: 1, 0xef3e: 1, 0xf1b2: 1}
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
            "time_order_valid":all(a.ns<=b.ns for a,b in zip(events,events[1:])),
            "interpretation":"Selected CPU MMIO only; candidate bits not verified hardware. No IRQ, shared RAM, or branch-mask inference."}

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
