#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Inspect only keyed source-set equality and population, never raw offsets."""
import hashlib,hmac,json,os,pathlib,re,secrets,struct,sys,tempfile

def load(path):
    rows={}
    for line in pathlib.Path(path).read_text(encoding="ascii").splitlines():
        p=line.split()
        if len(p)!=11 or not all(re.fullmatch(r"[0-9a-f]{64}",v) for v in p[3:8]):
            raise RuntimeError("Invalid private source-set comparison")
        event,rank,kind=map(int,p[:3]);n,code=map(int,p[8:10])
        if not (1<=event<=16 and 0<=rank<=16 and kind in (0,1) and 0<=code<=n<=8):
            raise RuntimeError("Invalid private source-set category")
        if (n==0 and p[10]!="-") or (n and not re.fullmatch(r"[0-9a-f]{64}",p[10])):
            raise RuntimeError("Invalid private source-set token")
        rows.setdefault((event,rank,kind),[]).append((n,code,p[10],tuple(p[3:8])))
    return rows

def fixture(binary,board):
    from test_byte_lane_nor_origins import run
    key=secrets.token_hex(32)
    with tempfile.TemporaryDirectory() as td:
        target=pathlib.Path(td)/"synthetic.private"
        os.environ["EGOLD_LANE_EXACT_ORIGINS"]="1"
        os.environ["EGOLD_CMP_EQUALITY_KEY"]=key
        os.environ["EGOLD_CMP_EQUALITY_FILE"]=str(target)
        try:
            run(pathlib.Path(binary),pathlib.Path(board))
            rows=load(target)
            assert set(rows)=={(1,0,1),(1,1,0)} and all(len(v)==1 for v in rows.values()),"Fixture source-set coverage"
            a,b=(v[0] for v in rows.values())
            assert a[:3]==b[:3] and a[0] in (1,2) and a[1]==0,"Synthetic known ordinary source population"
            # The dummy only reads the word starting at file offset 0x80.
            # For a byte-lane load the singleton is exact; for a conservative
            # word union both bytes are permissible in the documented set.
            offsets=[0x80]+([0x81] if a[0]==2 else [])
            msg=bytes([6,a[0]])+b"".join(struct.pack("<I",x) for x in offsets)
            expected=hmac.new(key.encode("ascii"),msg,hashlib.sha256).hexdigest()
            assert a[2]==expected,"Synthetic ordinary source identity through RAM/ALU"
            print("Synthetic ordinary-NOR source sets verified through RAM/ALU; candidate branch scopes match")
        finally:
            for k in ("EGOLD_LANE_EXACT_ORIGINS","EGOLD_CMP_EQUALITY_KEY","EGOLD_CMP_EQUALITY_FILE"):
                os.environ.pop(k,None)

def compare(paths):
    data=[load(p) for p in paths]
    for rank in (2,6):
        selected=[{k:v[0] for k,v in rows.items() if k[1]==rank and len(v)==1} for rows in data]
        common=set.intersection(*(set(x) for x in selected))
        out={"rank":rank,"samples":[len(x) for x in selected],"common_coordinates":len(common),
             "known_sets":[sum(v[0]>0 for v in x.values()) for x in selected],
             "size_histograms":[{str(n):sum(v[0]==n for v in x.values()) for n in range(9) if any(v[0]==n for v in x.values())} for x in selected],
             "observed_code_page_overlap_samples":[sum(v[0]>0 and v[1]>0 for v in x.values()) for x in selected],
             "ambiguous_coordinates":[sum(k[1]==rank and len(v)!=1 for k,v in rows.items()) for rows in data]}
        labels=("A_B","A_C","B_C")
        for pair,name in zip(((0,1),(0,2),(1,2)),labels):
            i,j=pair
            valid=[k for k in common if selected[i][k][0] and selected[j][k][0]]
            out[name]={"known_pair_samples":len(valid),"source_set_equal":sum(selected[i][k][2]==selected[j][k][2] for k in valid),
                       "cmp_and_branch_equal":sum(selected[i][k][3]==selected[j][k][3] for k in common)}
        print("Source-Equality "+json.dumps(out,sort_keys=True))
    if not all(data):raise RuntimeError("No candidate source samples")

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="fixture":fixture(*sys.argv[2:])
    elif len(sys.argv)==5 and sys.argv[1]=="compare":compare(sys.argv[2:])
    else:raise SystemExit("Usage: fixture qemu board | compare A B C")
