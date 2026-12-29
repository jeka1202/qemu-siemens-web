#!/usr/bin/env python3
"""Intel 28F640J3A, 8 MiB / 64 uniform 128 KiB blocks, public datasheet
290667-011 (April 2002), tables 24–29 and figure 6. The printed feature
hex and individual flag descriptions conflict; use the documented bit
meanings for the experimental profile. No device-specific OTP data.
"""
import argparse
from pathlib import Path
def c_array(name,data):
    return "static const uint8_t "+name+"[] = {\n    "+", ".join(f"0x{x:02X}" for x in data)+",\n};\n"
def apply(root):
    p=root/"hw/block/cfi-flash/parts.c";s=p.read_text()
    cfi=(b"QRY"+bytes.fromhex("01 00 31 00 00 00 00 00 27 36 00 00 07 07 0A 00 04 04 04 00")
         +bytes([23,2,0,5,0,1,63,0,0,2]))
    # 1.1; documented erase/program suspend, legacy lock, protection and page read.
    pri=b"PRI11"+bytes.fromhex("CE 00 00 00 01 01 00 33 00 01 80 00 03 03 03 00 00")
    assert len(cfi)==0x31-0x10 and (64*131072)==(1<<cfi[0x27-0x10])
    anchor="static const CFIFlashChip flashes[] = {"
    if s.count(anchor)!=1:raise RuntimeError("Pinned flash parts anchor missing")
    arrays=c_array("flash_0089_0017_cfi",cfi)+c_array("flash_0089_0017_pri",pri)
    entry="""
    {
        .vid = 0x0089, .pid = { 0x0017 },
        .cfi = flash_0089_0017_cfi,
        .cfi_size = ARRAY_SIZE(flash_0089_0017_cfi),
        .pri = flash_0089_0017_pri,
        .pri_size = ARRAY_SIZE(flash_0089_0017_pri),
        .rcr = 0, .ecr = 0, .indicator_bits = 0,
    },"""
    p.write_text(s.replace(anchor,arrays+anchor+entry,1))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
