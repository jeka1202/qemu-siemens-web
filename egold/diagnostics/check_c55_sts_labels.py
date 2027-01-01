#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Find fixed public net-label candidates on C55 IFX-A7 sheets 5 and 6.
OCR positions are not electrical continuity. No images or private data saved.
"""
import csv, io, re, shutil, subprocess, tempfile, urllib.request
from pathlib import Path
from PIL import Image, ImageOps
from check_c55_processor_revision import URL, run

allowed=re.compile(r"^(?:KP[01](?:[/._-]?T11)?|KB[01]|T11|STS|READY(?:[/_-]?BUSY)?|R210|D171|D201|M58LW064D|CC06IO|P[Bb][._-]?1|VEBU(?:[_-]?2[.,]?9)?|2[.,]9V)$",re.I)

def scan(im,root,page,region,method,mode,offset):
    p=root/"crop.png";im.save(p)
    raw=run(["tesseract",str(p),"stdout","--psm",str(mode),"tsv"],text=True).stdout
    tokens=[]
    for row in csv.DictReader(io.StringIO(raw),delimiter="\t"):
        try:
            token=row["text"].strip(" \t,;:()[]")
            conf=round(float(row["conf"]))
            x=int(row["left"])+int(row["width"])//2+offset[0]
            y=int(row["top"])+int(row["height"])//2+offset[1]
        except (KeyError,ValueError):continue
        if conf>=25 and allowed.fullmatch(token):
            tokens.append((token.upper(),x,y,conf))
    if tokens:print("STS-label-candidates",page,region,method,mode,sorted(set(tokens)))

def main():
    req=urllib.request.Request(URL,headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req,timeout=30) as r: data=r.read(5*1024*1024+1)
    if not data.startswith(b"Rar!") or len(data)>5*1024*1024:raise SystemExit("Public archive unavailable")
    seven=shutil.which("7z") or shutil.which("7zz")
    if not seven:raise SystemExit("Archive reader unavailable")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);arc=root/"schema.rar";arc.write_bytes(data)
        listing=run([seven,"l","-slt",str(arc)],text=True).stdout
        names=[x for x in re.findall(r"^Path = (.+)$",listing,re.M) if Path(x).name=="SIEMENS C55 2.pdf"]
        if len(names)!=1:raise SystemExit("Exact sheet unavailable")
        pdf=root/"schema.pdf";pdf.write_bytes(run([seven,"x","-so",str(arc),names[0]]).stdout)
        for page in (5,6):
            run(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-r","650","-gray","-png",str(pdf),str(root/"sheet")])
            base=Image.open(root/"sheet.png").convert("L")
            if page==5:base=base.rotate(270,expand=True)
            w,h=base.size
            for name,box in (("left",(0.05,0.05,0.56,0.95)),("right",(0.44,0.05,0.95,0.95))):
                x0,y0,x1,y1=tuple(round(v*(w if i%2==0 else h)) for i,v in enumerate(box))
                crop=ImageOps.autocontrast(base.crop((x0,y0,x1,y1)))
                for method,im in (("contrast",crop),("threshold",crop.point(lambda v:255 if v>170 else 0))):
                    scan(im,root,page,name,method,11,(x0,y0))
            print("STS-sheet-checked",page,w,h)
if __name__=="__main__":main()
