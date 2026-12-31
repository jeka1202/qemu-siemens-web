#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Corroborate chip revision text in the exact public C55 schematic sheets.

Only hardware model/revision candidates and OCR confidence are emitted.
No drawings, phone identifiers, firmware or downloaded documents are saved.
"""
import argparse
import csv
import io
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import urllib.request
from PIL import Image,ImageOps,ImageFilter

URL="https://drive.google.com/uc?export=download&id=1ciPpO_Tz9DNpWT2UpjxAUYg7F-SLCkOi"
PART=re.compile(r"(?i)(?:PMB[ _.-]*7850(?:E)?(?:[ _./-]*V?3[.,]?1[EFH])?(?:[ _./-]*M4[12])?|V?3[.,]1[EFH](?:[ _./-]*M4[12])?|M4[12]|D[ _.-]?171)")
def run(args,**kwargs):
    return subprocess.run(args,check=True,capture_output=True,timeout=90,**kwargs)

def report_image(path, label, crop, mode):
    raw=run(["tesseract",str(path),"stdout","--psm",str(mode),"tsv"],text=True).stdout
    reader=csv.DictReader(io.StringIO(raw),delimiter="\t")
    found=set()
    for row in reader:
        token=row.get("text","")
        try:conf=round(float(row["conf"]))
        except (ValueError,KeyError):continue
        if conf<20:continue
        # Only exact known technical model/revision tokens, including
        # candidates attached by underscores in the manufacturer's symbol.
        for m in PART.finditer(token):
            model=re.sub(r"[^A-Za-z0-9.,_]","",m.group()).upper()
            if len(model)<=32:
                found.add((model,conf))
    if found:
        print("Revision-candidates",label,crop,mode,sorted(found))

def board_pin_candidates(base,root,label):
    # These are exactly the four C60 board-version signals reported by hwdb.
    # Nothing about the C55 connections is assumed.
    pin=re.compile(r"^(?:P3[._:/-]?10|P7[._:/-]?10|P7[._:/-]?12|P8[._:/-]?14|HW[_-]?(?:CODING|CODE|VER)[0-9]*)$",re.I)
    adjacent=re.compile(r"^(?:D171|R[0-9]{2,4}|GND|NC|VEBU(?:[_-]?2[.,]?9)?|VCC|VREG[0-9]|HW[_-]?(?:CODING|CODE|VER)[0-9]*)$",re.I)
    w,h=base.size
    regions=[("left",(0.15,0.22,0.41,0.82)),("right",(0.45,0.22,0.83,0.82)),
             ("left-inner",(0.24,0.22,0.39,0.82)),("right-inner",(0.48,0.22,0.66,0.82))]
    for name,box in regions:
        region=ImageOps.autocontrast(base.crop(tuple(round(x*(w if i%2==0 else h)) for i,x in enumerate(box))))
        for method,im in (("contrast",region),("threshold",region.point(lambda x:255 if x>170 else 0))):
            dst=root/"pins.png";im.save(dst)
            for mode in (6,11):
                raw=run(["tesseract",str(dst),"stdout","--psm",str(mode),"tsv"],text=True).stdout
                tokens=[]
                for row in csv.DictReader(io.StringIO(raw),delimiter="\t"):
                    try:
                        token=row["text"].strip()
                        conf=round(float(row["conf"]))
                        y=int(row["top"])+int(row["height"])//2
                        x=int(row["left"])
                    except (ValueError,KeyError):continue
                    if conf>=25 and (pin.fullmatch(token) or adjacent.fullmatch(token)):
                        tokens.append((token.upper(),x,y,conf))
                for token,x,y,confidence in tokens:
                    if not pin.fullmatch(token):continue
                    near=[(other,c) for other,ox,oy,c in tokens if adjacent.fullmatch(other) and abs(oy-y)<=18 and abs(ox-x)<=1500]
                    print("Board-pin-candidate",label,name,method,mode,token,confidence,"row-labels",sorted(set(near)))
    print("Board-pin-sheet-checked",label)

def main():
    arg=argparse.ArgumentParser()
    arg.add_argument("--pins",action="store_true")
    args=arg.parse_args()
    req=urllib.request.Request(URL,headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req,timeout=30) as r:
        data=r.read(5*1024*1024+1)
    if not data.startswith(b"Rar!") or len(data)>5*1024*1024:
        raise SystemExit("Public schematic archive unavailable")
    seven=shutil.which("7z") or shutil.which("7zz")
    if not seven:raise SystemExit("Standard archive reader unavailable")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        archive=root/"reference.rar";archive.write_bytes(data)
        listing=run([seven,"l","-slt",str(archive)],text=True).stdout
        for num,label in ((2,"IFX-A7"),(3,"HIT-B2")):
            target=f"SIEMENS C55 {num}.pdf"
            names=[x for x in re.findall(r"^Path = (.+)$",listing,re.M) if Path(x).name==target]
            if len(names)!=1:raise SystemExit("Exact schematic sheet not found")
            pdf=root/f"{num}.pdf";pdf.write_bytes(run([seven,"x","-so",str(archive),names[0]]).stdout)
            if not pdf.read_bytes().startswith(b"%PDF-"):raise SystemExit("Invalid schematic")
            prefix=root/"sheet"
            run(["pdftoppm","-f","5","-l","5","-singlefile","-r","650","-gray","-png",str(pdf),str(prefix)])
            base=Image.open(str(prefix)+".png").rotate(270,expand=True).convert("L")
            if args.pins:
                board_pin_candidates(base,root,label)
                continue
            width,height=base.size
            # Center of actual processor symbol, with overlapping upper and
            # lower blocks: prior 500dpi row audit looked at lateral pins only.
            crops=[("center",(0.28,0.10,0.66,0.88)),
                   ("upper",(0.22,0.05,0.78,0.46)),
                   ("lower",(0.22,0.52,0.78,0.97))]
            for name,box in crops:
                im=base.crop(tuple(round(x*(width if i%2==0 else height)) for i,x in enumerate(box)))
                for method,prepared in (("contrast",ImageOps.autocontrast(im)),("threshold",ImageOps.autocontrast(im).point(lambda x:255 if x>175 else 0))):
                    dst=root/"region.png";prepared.save(dst)
                    for mode in (6,11):
                        report_image(dst,label,name+"-"+method,mode)
            print("Revision-sheet-checked",label)
if __name__=="__main__":
    main()
