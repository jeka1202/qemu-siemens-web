#!/usr/bin/env python3
"""Exact-artifact synthetic placement comparison; no original firmware."""
import argparse,json,pathlib
from test_itc_physical import run
p=argparse.ArgumentParser()
p.add_argument("qemu",type=pathlib.Path)
p.add_argument("board",type=pathlib.Path)
p.add_argument("--main",type=lambda x:int(x,16),required=True)
p.add_argument("--handler",type=lambda x:int(x,16),required=True)
p.add_argument("--report",type=pathlib.Path,required=True)
p.add_argument("--drain-cp-delay",action="store_true")
a=p.parse_args()
rows=[run(a.qemu,a.board,kind,level,marker_base=0xf700,
          main_address=a.main,handler_address=a.handler,drain_cp_delay=a.drain_cp_delay)
      for kind,level in (("single_before",0),("latency",0),("nesting",6))]
text=json.dumps(rows,indent=2)
a.report.write_text(text+"\n",encoding="utf-8")
print(text)
# A failing physical comparison is a measured result, not a failed harness.
assert len(rows)==3 and all(row.get("checks") and not row.get("harness_error") for row in rows)
