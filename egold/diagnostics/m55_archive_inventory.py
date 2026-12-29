#!/usr/bin/env python3
"""Inventory public M55 archive metadata only. Do not extract or inspect contents."""
import argparse,json,pathlib,re,subprocess
def inventory(archive):
    result=subprocess.run(["7z","l","-slt",str(archive)],capture_output=True,text=True,check=True,encoding="utf-8",errors="replace")
    rows=[]
    for section in re.split(r"\r?\n\r?\n",result.stdout):
        fields={}
        for line in section.splitlines():
            if " = " in line:
                k,v=line.split(" = ",1);fields[k]=v
        if "Path" not in fields or "Size" not in fields or not fields["Size"].isdigit():continue
        p=pathlib.PureWindowsPath(fields["Path"])
        extension=p.suffix.lower()
        if extension not in (".bin",".fls",".fbk",".exe",".zip",".rar",".7z"):continue
        size=int(fields["Size"])
        # Public logs need only ordinal, extension and size. No member names,
        # contents, account information, identifiers or EEPROM/OTP data.
        rows.append({"ordinal":len(rows),"extension":extension,"bytes":size,
            "fullflash_size_candidate":size in (4194304,8388608,12582912,14680064,16777216)})
    return {"archive":archive.name,"members":rows}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("archives",nargs="+",type=pathlib.Path);p.add_argument("--report",required=True,type=pathlib.Path);a=p.parse_args()
    r=[inventory(x) for x in a.archives]
    s=json.dumps(r,indent=2);a.report.write_text(s+"\n",encoding="utf-8");print(s)
