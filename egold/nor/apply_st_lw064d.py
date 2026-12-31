#!/usr/bin/env python3
"""ST M58LW064D candidate for C55 dump recorded manufacturer 0020, device 0017.
Manufacturer datasheet September 2004, tables 25–29. The A and D parts
share electronic signatures; this is the documented D variant, not a
confirmed mask or exact board revision. No device-specific factory data.
"""
import argparse
from pathlib import Path
def c_array(name,data):
    return "static const uint8_t "+name+"[] = {\n    "+", ".join(f"0x{x:02X}" for x in data)+",\n};\n"
def apply(root):
    p=root/"hw/block/cfi-flash/parts.c";s=p.read_text()
    cfi=(b"QRY"+bytes.fromhex("01 00 31 00 00 00 00 00 27 36 00 00 04 08 0A 00 04 04 04 00")
         +bytes([23,2,0,5,0,1,63,0,0,2]))
    # PRI 1.1: documented erase/program suspend, ordinary lock,
    # protection-register description, asynchronous page read.
    pri=b"PRI11"+bytes.fromhex("CE 00 00 00 01 01 00 33 00 01 80 00 03 03 03 00 00")
    assert len(cfi)==0x31-0x10 and len(pri)==0x47-0x31
    anchor="static const CFIFlashChip flashes[] = {"
    assert s.count(anchor)==1 and "flash_0020_0017_cfi" not in s
    arrays=c_array("flash_0020_0017_cfi",cfi)+c_array("flash_0020_0017_pri",pri)
    entry="""
    {
        .vid = 0x0020, .pid = { 0x0017 },
        .cfi = flash_0020_0017_cfi,
        .cfi_size = ARRAY_SIZE(flash_0020_0017_cfi),
        .pri = flash_0020_0017_pri,
        .pri_size = ARRAY_SIZE(flash_0020_0017_pri),
        .rcr = 0, .ecr = 0, .indicator_bits = 0,
    },"""
    p.write_text(s.replace(anchor,arrays+anchor+entry,1))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
