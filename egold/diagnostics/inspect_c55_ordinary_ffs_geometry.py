#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded read-only ordinary E-GOLD filesystem geometry check.

Independent implementation of the format documented by node-sie-ffs,
commit 8c6c92bb322d00bf57c81ebd2a74d00ffd2eb843,
src/fullflash/partitions.ts (MIT). Non-Card-Explorer layout only.
No detector/IMEI, directory entries, file names/data, protected state or
raw offsets exported. Only corroborated header/FIT shapes are counted.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct

UNIT=0x8000
HEADER=0x10
HEADER_SIZE=16
FIRST_FIT_SIZE=12
SIZE=0x800000
EXPECTED="e4d2ce52008ba703ad9c03163f0806e3f3d72d5fd44f4ad08abd51884750948f"

def classify(data, *, with_regions=False):
    if len(data)%UNIT or len(data)>16*1024*1024:
        raise ValueError("unsupported image size")
    def block_header(offset):
        pos=offset+HEADER
        return data[pos:pos+2]==b"\xfe\xfe" and data[pos+14:pos+16]==b"\xfe\xfe"
    def ffs_header(offset):
        if not block_header(offset):
            return False
        fragment=data[offset+HEADER+2:offset+HEADER+8].split(b"\0",1)[0]
        return b"FFS" in fragment and all(32<=c<127 for c in fragment)
    all_headers=[offset for offset in range(0,len(data),UNIT) if block_header(offset)]
    headers=[offset for offset in all_headers if ffs_header(offset)]
    candidates=[]
    for index,offset in enumerate(all_headers):
        if offset not in headers:
            continue
        limit=all_headers[index+1] if index+1<len(all_headers) else len(data)
        for end in range(offset+UNIT,limit+1,UNIT):
            entry=end-FIRST_FIT_SIZE
            state=data[entry]
            if state not in (0xfc,0xf0) or data[entry+11]!=state:
                continue
            ptr=struct.unpack_from("<I",data,entry+4)[0]
            base=ptr-(offset+HEADER+HEADER_SIZE)
            if 0<=base<0x1000000 and not(base&0xffff) and base+len(data)<=0x1000000:
                candidates.append((offset,end,base))
            # Like egoldFirstRecord: only the first boundary with FIT markers.
            break
    votes=Counter(base for _,_,base in candidates)
    dominant=votes.most_common(1)
    known=bool(dominant and dominant[0][1]>=2 and dominant[0][1]*2>len(candidates))
    regions=[(start,end) for start,end,base in candidates if known and base==dominant[0][0]]
    valid=all(0<=a<b<=len(data) for a,b in regions) and all(a[1]<=b[0] for a,b in zip(regions,regions[1:]))
    if not valid:
        regions=[]
    report = {
        "ordinary_ffs_headers":len(headers),
        "first_fit_candidates":len(candidates),
        "coherent_base_confirmed":known,
        "coherent_blocks":len(regions),
        "block_geometry_unambiguous":bool(regions) and valid,
        "unconfirmed_header_count":len(headers)-len(regions)
    }
    return (report,regions) if with_regions else report

def synth():
    d=bytearray(b"\xff")*(UNIT*4)
    def header(off,base,units):
        d[off+HEADER:off+HEADER+HEADER_SIZE]=b"\xfe\xfeFFS_0\x00"+bytes(6)+b"\xfe\xfe"
        end=off+units*UNIT
        at=end-FIRST_FIT_SIZE
        d[at]=d[at+11]=0xfc
        struct.pack_into("<I",d,at+4,base+off+HEADER+HEADER_SIZE)
    header(0,0x800000,1)
    header(UNIT,0x800000,2)
    good=classify(d)
    assert good=={"ordinary_ffs_headers":2,"first_fit_candidates":2,
        "coherent_base_confirmed":True,"coherent_blocks":2,
        "block_geometry_unambiguous":True,"unconfirmed_header_count":0}
    # Misaligned first-record address cannot manufacture a coherent map.
    struct.pack_into("<I",d,3*UNIT-FIRST_FIT_SIZE+4,0x12345)
    bad=classify(d)
    assert not bad["coherent_base_confirmed"] and bad["coherent_blocks"]==0
    print("Synthetic FFS geometry assertions passed")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--image",type=Path)
    a=p.parse_args()
    synth()
    if a.image:
        data=a.image.read_bytes()
        if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=EXPECTED:
            raise SystemExit("Original C55 reference mismatch")
        result=classify(data)
        if hashlib.sha256(a.image.read_bytes()).hexdigest()!=EXPECTED:
            raise SystemExit("Original changed")
        print("Ordinary-FFS-Geometry="+json.dumps(result,separators=(",",":")))

if __name__=="__main__":
    main()
