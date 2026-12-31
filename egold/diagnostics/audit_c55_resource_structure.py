#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Look only for ordinary text-resource table structure near a known literal.

The original public C55 is never modified. No strings other than the
already-public target, actual pointer locations, addresses, identifiers
or raw bytes are emitted. A numerical match is a candidate, not proof
of a resource index or a function's purpose.
"""
import hashlib,json,sys
from pathlib import Path

DUMP_HASH="e4d2ce52008ba703ad9c03163f0806e3f3d72d5fd44f4ad08abd51884750948f"
TEXT=b"Wrong Software"
BASE=0x800000

def hits(data,needle):
    i=-1
    while True:
        i=data.find(needle,i+1)
        if i<0:return
        yield i

def looks_like_record(data,position,lo,hi):
    if not lo<=position<hi or position<=0:return False
    if 32<=data[position-1]<=126:return False
    end=data.find(b"\0",position,min(position+81,hi))
    if end<0 or end-position<3:return False
    field=data[position:end]
    return all(32<=b<=126 for b in field) and any(65<=b<=90 or 97<=b<=122 for b in field)

def analyze(data):
    target=list(hits(data,TEXT))
    result={"literal_matches":len(target)}
    if len(target)!=1:return result
    pos=target[0]
    lo=max(0,pos-32768);hi=min(len(data),pos+32768)
    result["null_terminated"]=data[pos+len(TEXT):pos+len(TEXT)+1]==b"\0"
    result["length_prefix_u8"]=data[pos-1:pos]==bytes([len(TEXT)])
    result["length_prefix_u16_le"]=data[pos-2:pos]==len(TEXT).to_bytes(2,"little")
    result["local_record_count_lower_bound"]=sum(looks_like_record(data,n,lo,hi) for n in range(lo,hi))
    bank=pos&~0xffff
    encodings=[
        ("physical_u24_le",3,"little",BASE+pos,lambda n:n-BASE),
        ("physical_u24_be",3,"big",BASE+pos,lambda n:n-BASE),
        ("flash_offset_u24_le",3,"little",pos,lambda n:n),
        ("flash_offset_u24_be",3,"big",pos,lambda n:n),
        ("within_segment_u16_le",2,"little",pos&0xffff,lambda n:bank+n),
        ("within_segment_u16_be",2,"big",pos&0xffff,lambda n:bank+n),
        ("within_page_u16_le",2,"little",pos&0x3fff,lambda n:(pos&~0x3fff)+n if n<0x4000 else -1),
    ]
    rows=[]
    for name,width,endian,needle,resolve in encodings:
        raw=list(hits(data,needle.to_bytes(width,endian)))
        structural=0;best=0;monotonic=0
        # Exclude the immediate text region; a table must be elsewhere.
        for loc in raw:
            if lo<=loc<hi:continue
            neighbors=[]
            for k in range(-8,9):
                if k==0:continue
                at=loc+k*width
                if at<0 or at+width>len(data):continue
                value=resolve(int.from_bytes(data[at:at+width],endian))
                if looks_like_record(data,value,lo,hi):neighbors.append((k,value))
            count=len({value for _,value in neighbors})
            best=max(best,count)
            if count>=4:
                structural+=1
                if all(a[1]<=b[1] for a,b in zip(neighbors,neighbors[1:])):
                    monotonic+=1
        rows.append({"encoding":name,"numeric_matches":len(raw),
                     "candidate_tables_with_four_nearby_text_records":structural,
                     "monotonic_candidate_tables":monotonic,"best_neighbor_count":best})
    result["candidate_encodings"]=rows
    return result

if __name__=="__main__":
    p=Path(sys.argv[1]);original=p.read_bytes()
    if len(original)!=8*1024*1024 or hashlib.sha256(original).hexdigest()!=DUMP_HASH:
        raise SystemExit("Public reference mismatch")
    print("C55 resource structure:",json.dumps(analyze(original)))
    if hashlib.sha256(p.read_bytes()).hexdigest()!=DUMP_HASH:
        raise SystemExit("Original changed")
