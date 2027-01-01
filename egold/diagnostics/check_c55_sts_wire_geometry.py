#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check raster wire continuity between prior public STS/KP1 label positions.
No drawing pixels, screenshots, or guest data are emitted.
A continuous line is corroboration, not a substitute for the exact die mux.
"""
import re, shutil, tempfile, urllib.request, json
from pathlib import Path
from PIL import Image,ImageOps,ImageFilter
from check_c55_processor_revision import URL,run

def continuity(im,left,right,top,bottom):
    crop=ImageOps.autocontrast(im.crop((left,top,right,bottom)))
    # Tolerate a few pixels of raster/scan variation without joining
    # neighboring labeled rows.
    mask=crop.point(lambda v:0 if v<170 else 255).filter(ImageFilter.MinFilter(5))
    w,h=mask.size
    best=None
    for y in range(h):
        row=[mask.getpixel((x,y))==0 for x in range(w)]
        gap=longest=runlen=maxrun=0
        for dark in row:
            if dark:
                maxrun=max(maxrun,runlen+1);runlen+=1;gap=0
            else:
                runlen=0;gap+=1;longest=max(longest,gap)
        stats=(sum(row),-longest,maxrun,y)
        if best is None or stats[:3]>best[:3]:best=stats
    covered,negative_gap,maxrun,y=best
    return {"coverage_percent":round(100*covered/w,1),
            "longest_gap_px":-negative_gap,"longest_dark_run_px":maxrun,
            "span_px":w,"near_same_label_row":abs(top+y-3558)<=75}

def main():
    req=urllib.request.Request(URL,headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req,timeout=30) as r:data=r.read(5*1024*1024+1)
    if not data.startswith(b"Rar!") or len(data)>5*1024*1024:raise SystemExit("Public archive unavailable")
    seven=shutil.which("7z") or shutil.which("7zz")
    if not seven:raise SystemExit("Archive reader unavailable")
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);arc=root/"schema.rar";arc.write_bytes(data)
        listing=run([seven,"l","-slt",str(arc)],text=True).stdout
        names=[x for x in re.findall(r"^Path = (.+)$",listing,re.M) if Path(x).name=="SIEMENS C55 2.pdf"]
        if len(names)!=1:raise SystemExit("Exact sheet unavailable")
        pdf=root/"schema.pdf";pdf.write_bytes(run([seven,"x","-so",str(arc),names[0]]).stdout)
        run(["pdftoppm","-f","5","-l","5","-singlefile","-r","650","-gray","-png",str(pdf),str(root/"sheet")])
        base=Image.open(root/"sheet.png").convert("L").rotate(270,expand=True)
        if base.size!=(5372,7602):raise SystemExit("Different source raster geometry")
        # Exclude the OCR label boxes, test the intervening horizontal span.
        stats=continuity(base,1040,1590,3483,3634)
        print("STS-wire-raster="+json.dumps(stats,separators=(",",":")))
if __name__=="__main__":main()
