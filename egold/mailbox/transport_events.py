#!/usr/bin/env python3
"""Summarize the provisional mailbox's event-only log, never command words.
Classify fresh versus repeated request notifications by command-register write
generation. Counts describe the current emulator's transport, not physical
OAK78 semantics or the firmware decision selecting Wrong Software.
"""
from collections import Counter
import re

EVENT = re.compile(r"egold-mbox-device ns=(\d+) event=(read|write|accept|unsupported|complete|transport-busy|transport-idle|command-byte-write) off=([0-6]) select=([01]) busy=([01]) done=([01]) pulse=([01])\b")
RASTER = re.compile(r"\begold-pcf8812-aggregate bytes=(\d+)\b")

def summarize(lines):
    phase="pre_first_raster"
    generation=0
    last_request=None
    unsupported_open=False
    truncated=False
    counts=Counter()
    freshness=Counter()
    follow=Counter()
    for line in lines:
        if "egold-mbox-device truncated" in line:
            truncated=True
        hit=RASTER.search(line)
        if hit:
            n=int(hit[1])
            if n>=816 and phase=="pre_first_raster":phase="between_rasters"
            if n>=918 and phase=="between_rasters":phase="later"
        e=EVENT.search(line)
        if not e:continue
        _,kind,offset,select,busy,done,pulse=e.groups()
        offset=int(offset)
        if phase!="later":
            counts[(phase,kind,offset)]+=1
        if kind=="write" and offset==0:
            generation+=1
            unsupported_open=False
        elif kind in ("accept","unsupported"):
            if generation==0: fresh="no-recorded-command-write"
            elif generation==last_request: fresh="repeat-same-write-generation"
            else: fresh="fresh-command-write-generation"
            if phase!="later":
                freshness[(phase,kind,fresh)]+=1
            last_request=generation
            unsupported_open=kind=="unsupported"
        elif unsupported_open and phase!="later" and kind=="read" and offset in (0,4):
            follow[(phase,"status" if offset==4 else "command",busy,done)]+=1
    return {"events":[[list(k),v] for k,v in sorted(counts.items())],
            "request_freshness":[[list(k),v] for k,v in sorted(freshness.items())],
            "reads_after_unsupported":[[list(k),v] for k,v in sorted(follow.items())],
            "trace_truncated":truncated}

if __name__=="__main__":
    def ev(kind,off,busy=0,done=0):
        return f"egold-mbox-device ns=100 event={kind} off={off} select=1 busy={busy} done={done} pulse=1"
    x=summarize([ev("write",0),ev("unsupported",0),ev("read",4),ev("unsupported",0),
                 ev("write",0),ev("unsupported",0),ev("read",0),
                 "egold-pcf8812-aggregate bytes=816","egold-pcf8812-aggregate bytes=918",ev("read",4)])
    assert x["request_freshness"]==[
        [["pre_first_raster","unsupported","fresh-command-write-generation"],2],
        [["pre_first_raster","unsupported","repeat-same-write-generation"],1]]
    assert sum(v for _,v in x["reads_after_unsupported"])==2
    print("Synthetic event-only freshness classifier passed.")
