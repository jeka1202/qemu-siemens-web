#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Inspect public C60 diagram-set labels as a reference for C55 board wiring.

No handset image, no source documents or private data emitted. This is not
a C60 firmware test. Coordinate proximity is not electrical continuity.
"""
import re
import subprocess
from pathlib import Path
from html.parser import HTMLParser
import urllib.request
import tempfile,shutil
from PIL import Image,ImageOps
import csv,io

CATALOG="https://www.mobilephone-manualsonline.com/siemens/"
PINS=re.compile(r"^(?:P3[._:/-]?10|P7[._:/-]?10|P7[._:/-]?12|P8[._:/-]?14|HW[_-]?(?:CODING|CODE|VER)[0-9]*)$",re.I)
NEAR=re.compile(r"^(?:D171|R[0-9]{2,4}|GND|NC|VEBU(?:[_-]?2[.,]?9)?|VCC|VREG[0-9]|[A-U][0-9]{1,2}|HW[_-]?(?:CODING|CODE|VER)[0-9]*)$",re.I)
class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current=None
        self.items=[]
    def handle_starttag(self,tag,attrs):
        if tag=="a":self.current=[dict(attrs).get("href",""),""]
    def handle_data(self,data):
        if self.current is not None:self.current[1]+=data
    def handle_endtag(self,tag):
        if tag=="a" and self.current is not None:
            self.items.append(self.current);self.current=None

def fetch(url,limit=8*1024*1024):
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req,timeout=40) as r:
        data=r.read(limit+1)
    if len(data)>limit:raise ValueError("Source too large")
    return data

def call(args,**kw):
    return subprocess.run(args,capture_output=True,check=True,timeout=90,**kw).stdout

def scan_text(text,label,mode):
    count=0
    for line in text.splitlines():
        words=[w.strip("();,") for w in line.split()]
        hits=[w.upper() for w in words if PINS.fullmatch(w)]
        if hits:
            near=[w.upper() for w in words if NEAR.fullmatch(w)]
            print("Reference-board-label",label,mode,sorted(set(hits)),"neighbor-candidates",sorted(set(near))[:16])
            count+=1
    return count

def inspect(pdf,root,label):
    info=call(["pdfinfo",str(pdf)],text=True)
    match=re.search(r"^Pages:\s*(\d+)",info,re.M)
    if not match:return
    pages=int(match.group(1))
    print("Reference-PDF",label,"pages",pages)
    if pages<4:return
    # The diagram set may number a cover before physical sheet 4.
    # Identify the actual CPU symbol before inspecting any port positions.
    for page in (4,5,3,6):
        if page>pages:continue
        prefix=root/"page"
        call(["pdftoppm","-f",str(page),"-l",str(page),"-singlefile","-r","600","-gray","-png",str(pdf),str(prefix)])
        base=Image.open(str(prefix)+".png").convert("L")
        for rotation in (0,90,270):
            im=ImageOps.autocontrast(base.rotate(rotation,expand=True))
            w,h=im.size
            middle=im.crop((int(w*.22),int(h*.10),int(w*.78),int(h*.90)))
            img=root/"center.png";middle.save(img)
            raw=call(["tesseract",str(img),"stdout","--psm","11"],text=True)
            # Require the exact model text, not a loose designator alone.
            if not re.search(r"PMB[\s_.-]*7850",raw,re.I):
                continue
            print("Reference-CPU-sheet",label,page,rotation)
            for side,box in (("left",(0.13,0.12,0.44,0.90)),("right",(0.43,0.12,0.88,0.90))):
                crop=im.crop(tuple(round(x*(w if i%2==0 else h)) for i,x in enumerate(box)))
                target=root/"pins.png";crop.save(target)
                raw=call(["tesseract",str(target),"stdout","--psm","11","tsv"],text=True)
                rows=[]
                for rec in csv.DictReader(io.StringIO(raw),delimiter="\t"):
                    try:
                        token=rec["text"].strip("();,")
                        c=round(float(rec["conf"]));x=int(rec["left"]);y=int(rec["top"])+int(rec["height"])//2
                    except (KeyError,ValueError):
                        continue
                    if c>=25 and (PINS.fullmatch(token) or NEAR.fullmatch(token)):
                        rows.append((token.upper(),x,y,c))
                for token,x,y,c in rows:
                    if not PINS.fullmatch(token):continue
                    near=sorted(set((q,d) for q,a,b,d in rows if NEAR.fullmatch(q) and abs(b-y)<=16 and abs(x-a)<=1400))
                    print("Reference-board-OCR",label,page,rotation,side,token,c,"row-labels",near[:16])
            return
    print("Reference-CPU-sheet-not-identified",label)

def main():
    parser=Links()
    parser.feed(fetch(CATALOG).decode("utf-8","replace"))
    sources=[]
    for link,label in parser.items:
        label=" ".join(label.split())
        if not re.search(r"\bC60\b",label,re.I) or "Schematic Diagrams" not in label:
            continue
        m=re.search(r"https://drive\.google\.com/file/d/([A-Za-z0-9_-]+)/view",link)
        if m and m.group(1) not in [a for a,_ in sources]:
            sources.append((m.group(1),label))
    print("Reference-catalog-C60-candidates",len(sources))
    if not sources:return
    # Exact C60 archive first, then the combined C60 diagram set.
    sources.sort(key=lambda a:(len(a[1]),a[1]))
    seven=shutil.which("7z") or shutil.which("7zz")
    if not seven:raise SystemExit("Archive reader unavailable")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        checked=0
        for file_id,label in sources[:1]:
            print("Reference-archive",label[:100],"https://drive.google.com/file/d/"+file_id+"/view")
            try:raw=fetch("https://drive.google.com/uc?export=download&id="+file_id)
            except Exception as e:
                print("Reference-unavailable",type(e).__name__);continue
            if not raw.startswith((b"Rar!",b"PK")):
                print("Reference-not-archive");continue
            archive=root/"source.rar";archive.write_bytes(raw)
            listing=call([seven,"l","-slt",str(archive)],text=True)
            names=[n for n in re.findall(r"^Path = (.+)$",listing,re.M) if n.lower().endswith(".pdf")]
            print("Reference-PDF-count",len(names))
            names=[n for n in names if re.search(r"\bC60\b",Path(n).name,re.I)]
            names.sort(key=lambda n:len(Path(n).name))
            for n in names[:1]:
                pdf=root/"ref.pdf";pdf.write_bytes(call([seven,"x","-so",str(archive),n]))
                if not pdf.read_bytes().startswith(b"%PDF-"):continue
                inspect(pdf,root,Path(n).name)
                checked+=1
                if checked>=1:break
            if checked>=1:break
        print("Reference-documents-checked",checked)
if __name__=="__main__":main()
