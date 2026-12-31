#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pass only corroborated ordinary FFS ranges to a local observation process."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from inspect_c55_ordinary_ffs_geometry import classify,EXPECTED,SIZE

if len(sys.argv)<4 or sys.argv[2]!="--":
    raise SystemExit("Usage: run_c55_ordinary_ffs_observe.py IMAGE -- COMMAND...")
path=Path(sys.argv[1])
data=path.read_bytes()
if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=EXPECTED:
    raise SystemExit("Original C55 reference mismatch")
meta, ranges=classify(data,with_regions=True)
if not meta["block_geometry_unambiguous"] or meta["unconfirmed_header_count"] or not 2<=len(ranges)<=8:
    raise SystemExit("Ordinary filesystem geometry not fully corroborated")
del data
env=os.environ.copy()
env["EGOLD_LANE_RUNTIME_TOUCH"]="0"
env["EGOLD_LANE_FFS_RANGES"]=",".join(f"{start}:{end}" for start,end in ranges)
try:
    result=subprocess.run(sys.argv[3:],env=env,check=False)
finally:
    if hashlib.sha256(path.read_bytes()).hexdigest()!=EXPECTED:
        raise SystemExit("Original changed")
raise SystemExit(result.returncode)
