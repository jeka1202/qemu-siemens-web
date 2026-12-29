#!/usr/bin/env python3
"""Metadata and a single cold-vector presence test on an unchanged 8 MiB image.
No arbitrary scan or data output, no identity regions, no reconstruction.
"""
import argparse,hashlib,json,pathlib
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("image",type=pathlib.Path);p.add_argument("--report",type=pathlib.Path,required=True);a=p.parse_args()
    data=a.image.read_bytes()
    r={"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),"exact_8MiB":len(data)==0x800000,
       "reset_vector_far_jump_present":len(data)==0x800000 and data[0x7fffc]==0xfa}
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
