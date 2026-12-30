#!/usr/bin/env python3
"""Count candidate pointer representations of a single public LCD string.
Pure read-only analysis. No arbitrary data, offsets, values or code exports.
Candidate occurrences are not proven references.
"""
import argparse, hashlib, json, pathlib, re

TOKEN = b"Wrong Software"

def summarize(buf):
    matches = list(re.finditer(re.escape(TOKEN), buf))
    result = {"exact_ascii_count": len(matches), "pointer_candidates": []}
    if len(matches) != 1:
        return result
    pos = matches[0].start()
    # File-relative and possible high contiguous 8 MiB bus mapping;
    # no claim that either matches actual CPU mapping in this firmware.
    for name, base in (("file_relative",0),("high_8m_hypothesis",0x800000)):
        address = base + pos
        if address >= 1<<24:
            continue
        for width in (3,4):
            pattern = address.to_bytes(width,"little")
            hits = list(re.finditer(re.escape(pattern),buf))
            result["pointer_candidates"].append({
                "mapping_hypothesis":name,"format":f"le{8*width}",
                "occurrences":len(hits),
                "aligned_word_occurrences":sum(m.start()%2==0 for m in hits)
            })
    result["note"] = "Coincidence counts only; no executed reference or verified EBU mapping."
    return result

def selftest():
    b=bytearray(128);b[24:24+len(TOKEN)]=TOKEN
    b[70:74]=(24).to_bytes(4,"little")
    r=summarize(bytes(b))
    assert r["exact_ascii_count"]==1
    assert next(p for p in r["pointer_candidates"] if p["mapping_hypothesis"]=="file_relative" and p["format"]=="le32")["occurrences"]==1
    assert summarize(TOKEN+TOKEN)["pointer_candidates"]==[]

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("image",type=pathlib.Path,nargs="?")
    p.add_argument("--sha256");p.add_argument("--report",type=pathlib.Path)
    a=p.parse_args();selftest()
    if a.image:
        data=a.image.read_bytes()
        if len(data)!=8388608 or hashlib.sha256(data).hexdigest()!=a.sha256:
            raise SystemExit("Reference checksum mismatch")
        r=summarize(data);r["unchanged_image"]=hashlib.sha256(a.image.read_bytes()).hexdigest()==a.sha256
        text=json.dumps(r,indent=2)
        if a.report:a.report.write_text(text+"\n",encoding="utf-8")
        print(text)
