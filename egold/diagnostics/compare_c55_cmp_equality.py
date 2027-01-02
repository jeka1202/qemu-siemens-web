#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare ephemeral keyed tokens, reporting only counts/equality."""
import collections,hashlib,hmac,json,os,pathlib,re,secrets,struct,sys,tempfile

def load(path):
    rows={}
    for line in pathlib.Path(path).read_text(encoding="ascii").splitlines():
        parts=line.split()
        if len(parts)!=8 or not all(re.fullmatch(r"[0-9a-f]{64}",p) for p in parts[3:]):
            raise RuntimeError("Invalid private comparison output")
        event,rank,kind=map(int,parts[:3])
        if not (1<=event<=16 and 0<=rank<=16 and kind in (0,1)):
            raise RuntimeError("Invalid structural coordinate")
        rows.setdefault((event,rank,kind),[]).append(tuple(parts[3:]))
    return rows

def key_token(key,domain,value,width=0):
    return hmac.new(key.encode("ascii"),struct.pack("<BII",domain,value,width),hashlib.sha256).hexdigest()

def synthetic(binary,board):
    from test_byte_lane_nor_origins import run
    key=secrets.token_hex(32)
    with tempfile.TemporaryDirectory() as td:
        target=pathlib.Path(td)/"synthetic.private"
        os.environ["EGOLD_CMP_EQUALITY_KEY"]=key
        os.environ["EGOLD_CMP_EQUALITY_FILE"]=str(target)
        try:
            run(pathlib.Path(binary),pathlib.Path(board))
            rows=load(target)
            wanted={(1,0,1),(1,1,0)}
            assert set(rows)==wanted and all(len(v)==1 for v in rows.values()),"Fixture CMP identity coverage"
            a,b=(rows[k][0] for k in sorted(wanted))
            assert a[:4]==b[:4] and a[4]!=b[4],"Fixture CMP and branch identities"
            assert a[:4]==(key_token(key,1,0xf310,1),key_token(key,2,2,1),key_token(key,3,0,1),key_token(key,4,0)), "Fixture native PC, operands and Z"
            print("Synthetic keyed CMP identity fixture passed: compare producer and both branch scopes")
        finally:
            os.environ.pop("EGOLD_CMP_EQUALITY_KEY",None)
            os.environ.pop("EGOLD_CMP_EQUALITY_FILE",None)

def compare(paths):
    data=[load(p) for p in paths]
    for rank in (2,6):
        selected=[{k:v[0] for k,v in rows.items() if k[1]==rank and len(v)==1} for rows in data]
        ambiguous=[sum(1 for k,v in rows.items() if k[1]==rank and len(v)!=1) for rows in data]
        common=set.intersection(*(set(x) for x in selected))
        summary={"rank":rank,"samples":[len(x) for x in selected],
                 "ambiguous_coordinates":ambiguous,"common_coordinates":len(common),
                 "distinct_cmp_sites":[len({v[0] for v in x.values()}) for x in selected]}
        for name,i,j in (("A_B",0,1),("A_C",0,2),("B_C",1,2)):
            summary[name]={field:sum(selected[i][k][n]==selected[j][k][n] for k in common)
                           for n,field in enumerate(("cmp_site_and_width_equal","left_operand_equal","right_operand_equal","native_Z_equal","conditional_site_equal"))}
        print("CMP-Equality "+json.dumps(summary,sort_keys=True))
    if not all(data):
        raise RuntimeError("No private CMP samples")

if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="fixture":synthetic(*sys.argv[2:])
    elif len(sys.argv)==5 and sys.argv[1]=="compare":compare(sys.argv[2:])
    else:raise SystemExit("Usage: fixture qemu board | compare A B C")
