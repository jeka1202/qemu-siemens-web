#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in bounded abstract category detail for untagged live intervals.
Zero provenance is not independence; no values, addresses or branch truth.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"target/c166/op_helper.c"
s=p.read_text()
a="        if(r->tag && tagged<64){"
assert s.count(a)==1
s=s.replace(a,'        if((r->tag || g_strcmp0(g_getenv("EGOLD_LANE_ALL_CATEGORIES"),"1")==0) && tagged<64){',1)
p.write_text(s)
