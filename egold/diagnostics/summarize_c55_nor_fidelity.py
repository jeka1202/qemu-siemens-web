#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Aggregate backing-to-operand fidelity only, never private values/tokens."""
import json,os,pathlib,re,secrets,sys,tempfile
def load(path):
    rows={}
    for line in pathlib.Path(path).read_text(encoding="ascii").splitlines():
        p=line.split()
        if len(p)!=12 or not all(re.fullmatch(r"[0-9a-f]{64}",v) for v in p[3:8]):
            raise RuntimeError("Invalid private fidelity row")
        event,rank,kind=map(int,p[:3]);n,code=map(int,p[8:10]);f=int(p[11])
        if not (1<=event<=16 and 0<=rank<=16 and kind in (0,1) and 0<=code<=n<=8 and f in (0,1,2)):
            raise RuntimeError("Invalid fidelity category")
        if (n==0 and (p[10]!="-" or f!=0)) or (n and not re.fullmatch(r"[0-9a-f]{64}",p[10])):
            raise RuntimeError("Invalid source set")
        rows.setdefault((event,rank,kind),[]).append((n,f))
    return rows
def fixture(binary,board):
    from test_byte_lane_nor_origins import run
    with tempfile.TemporaryDirectory() as td:
        target=pathlib.Path(td)/"synthetic.private"
        env={"EGOLD_LANE_EXACT_ORIGINS":"1","EGOLD_LANE_VALUE_FIDELITY":"1",
             "EGOLD_LANE_VALUE_FIDELITY_TEST":"1",
             "EGOLD_CMP_EQUALITY_KEY":secrets.token_hex(32),"EGOLD_CMP_EQUALITY_FILE":str(target)}
        os.environ.update(env)
        try:
            run(pathlib.Path(binary),pathlib.Path(board))
            rows=load(target)
            assert set(rows)=={(1,0,1),(1,1,0)} and all(len(v)==1 for v in rows.values())
            a,b=(v[0] for v in rows.values())
            assert a==b and a in ((1,1),(2,0)),"Synthetic known array-to-CMP fidelity"
            print("Synthetic backing-fidelity categories and two branch scopes verified")
        finally:
            for k in env:os.environ.pop(k,None)
def summarize(path):
    rows=load(path)
    for rank in (2,6):
        valid=[v[0] for k,v in rows.items() if k[1]==rank and len(v)==1]
        out={"rank":rank,"samples":len(valid),
             "ambiguous_coordinates":sum(k[1]==rank and len(v)!=1 for k,v in rows.items()),
             "unknown":sum(f==0 for n,f in valid),"matches_backing":sum(f==1 for n,f in valid),
             "differs_from_backing":sum(f==2 for n,f in valid)}
        print("CMP-Fidelity "+json.dumps(out,sort_keys=True))
    if not rows:raise RuntimeError("No candidate fidelity samples")
if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="fixture":fixture(*sys.argv[2:])
    elif len(sys.argv)==3 and sys.argv[1]=="summarize":summarize(sys.argv[2])
    else:raise SystemExit("Usage: fixture qemu board | summarize private-file")
