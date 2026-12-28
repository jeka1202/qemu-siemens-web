#!/usr/bin/env python3
"""Experimental read mapping for the C60 linear-address board only.

The original boot reads SecSi at virtual SoC address 0x800010. The
synthetic 0.18 trace confirms the linear A23 net exposes array offset
0x800010 rather than the first flash sector. Preserve the entire array
and ordinary chip behavior; model only the observed read alias in
SecSi mode, opt-in and restricted to the experimental LV128ML board.
This is not a proven physical wiring rule, and writes are not aliased.
"""
import argparse
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError("Pinned source anchor missing: "+a)
    return s.replace(a,b,1)

def apply(qemu):
    p=qemu/"hw/block/cfi-flash/cfi-flash.h"
    s=p.read_text()
    s=once(s,"    bool c166_byte_writes;","    bool c166_byte_writes;\n    bool c166_secsi_read_alias;")
    p.write_text(s)
    p=qemu/"hw/block/cfi-flash/cfi-flash.c"
    s=p.read_text()
    a='    DEFINE_PROP_BOOL("c166-byte-writes", CFIFlashState, c166_byte_writes, false),'
    s=once(s,a,a+'\n    DEFINE_PROP_BOOL("c166-secsi-read-alias", CFIFlashState, c166_secsi_read_alias, false),')
    p.write_text(s)
    p=qemu/"hw/block/cfi-flash/amd.c"
    s=p.read_text()
    a="""        case CFI_AMD_MODE_SECSI_SECTOR: {
            uint16_t *otp_data;
            uint32_t data_index;
            if (cfi_amd_secsi_find(flash, offset, &otp_data, &data_index))
                return otp_data[data_index];
            return cfi_flash_array_read(p, offset, size);
        }"""
    b="""        case CFI_AMD_MODE_SECSI_SECTOR: {
            uint16_t *otp_data;
            uint32_t data_index;
            uint32_t secsi_offset = offset;
            /* Experimental C60 virtual linear A23 arrangement; do not
             * change the read-array map or allow aliased OTP programming. */
            if (flash->c166_secsi_read_alias &&
                flash->vid == 0x0001 && flash->pid[0] == 0x227E &&
                flash->pid[1] == 0x2212 && flash->pid[2] == 0x2200 &&
                offset >= 0x800000 && offset < 0x800100) {
                secsi_offset -= 0x800000;
            }
            bool secsi_backing = cfi_amd_secsi_find(flash, secsi_offset, &otp_data, &data_index);
            /* Hardware address routing diagnostic only. Never log data. */
            DEBUG_LOG(&flash->dbg, "SecSi read route offset=%08X mapped=%08X backing=%s\\n",
                      offset, secsi_offset, secsi_backing ? "secsi" : "array");
            if (secsi_backing)
                return otp_data[data_index];
            return cfi_flash_array_read(p, offset, size);
        }"""
    s=once(s,a,b)
    p.write_text(s)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=Path)
    apply(p.parse_args().qemu)
