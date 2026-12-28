#!/usr/bin/env python3
"""AM29LV128ML / C60 AMD variant (0001:227E:2212:2200).
AMD datasheet 25270C7, Tables 3, 6–9: 16 MiB, 256 uniform 64 KiB sectors,
32-byte write buffer, PRI 1.3, low-address WP#, customer-lockable SecSi.
https://datasheet.octopart.com/AM29LV128MH123REI-Cypress-Semiconductor-datasheet-11884096.pdf
C166 external bus replicates MOVB data on both 16-bit halves; opt in for
board flash, leaving existing AMD parts and boards unchanged.
"""
import argparse
from pathlib import Path

CFI=bytes.fromhex("51 52 59 02 00 40 00 00 00 00 00 27 36 00 00 07 07 0A 00 01 05 04 00 18 02 00 05 00 01 FF 00 00 01")+bytes(12)
PRI=bytes.fromhex("50 52 49 31 33 08 02 01 01 04 00 00 01 B5 C5 04 01")

def arr(name,data):
    return "static const uint8_t "+name+"[] = {\n"+ "\n".join("    "+", ".join(f"0x{x:02X}" for x in data[i:i+16])+"," for i in range(0,len(data),16))+"\n};\n"
def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("missing/ambiguous "+repr(a))
    return s.replace(a,b,1)
def apply(qemu):
    root=qemu/"hw/block/cfi-flash"
    assert len(CFI)==0x3d-0x10 and len(PRI)==0x51-0x40
    assert (1<<CFI[0x27-0x10])==16*1024*1024
    p=root/"parts.c";s=p.read_text();anchor="static const CFIFlashChip flashes[] = {"
    s=once(s,anchor,arr("flash_0001_227e_2212_2200_cfi",CFI)+arr("flash_0001_227e_2212_2200_pri",PRI)+anchor+"""
    {
        .vid = 0x0001, .pid = { 0x227E, 0x2212, 0x2200 },
        .cfi = flash_0001_227e_2212_2200_cfi,
        .cfi_size = ARRAY_SIZE(flash_0001_227e_2212_2200_cfi),
        .pri = flash_0001_227e_2212_2200_pri,
        .pri_size = ARRAY_SIZE(flash_0001_227e_2212_2200_pri),
        .rcr = 0, .ecr = 0, .indicator_bits = 0x0008,
    },
""");p.write_text(s)
    p=root/"cfi-flash.h";s=p.read_text();s=once(s,"    bool dyb_protected;","    bool dyb_protected;\n    bool c166_byte_writes;");p.write_text(s)
    p=root/"cfi-flash.c";s=p.read_text();anchor='    DEFINE_PROP_BOOL("dyb-protected", CFIFlashState, dyb_protected, false),';s=once(s,anchor,anchor+'\n    DEFINE_PROP_BOOL("c166-byte-writes", CFIFlashState, c166_byte_writes, false),');p.write_text(s)
    p=root/"amd.c";s=p.read_text()
    anchor="    uint16_t value = value64;\n\n    if (size != 2) {"
    s=once(s,anchor,"""    uint16_t value = value64;

    /* C166 on a 16-bit EBU duplicates the byte on both halves.
     * Flash has no separate byte-write pins. For command cycles only
     * DQ7:0 matters; actual word-program/buffer data is replicated. */
    if (size == 1 && flash->c166_byte_writes) {
        offset &= ~1U;
        value &= 0xff;
        if (chip_state->program_setup || ap->pending == CFI_AMD_PENDING_BUFFER_LOAD) {
            value |= value << 8;
        }
        size = 2;
    }

    if (size != 2) {""")
    # Table 10 specifies CFI-query word address 0x55, distinct from
    # the later AMD part's unlock address 0x555.
    anchor="    bool query_command = value == CFI_AMD_CMD_CFI_QUERY &&\n        cfi_amd_unlock_addr_is(chip_state, offset, CFI_AMD_UNLOCK1_ADDR);"
    s=once(s,anchor,"""    uint32_t query_addr = (flash->vid == 0x0001 && flash->pid[0] == 0x227E &&
                           flash->pid[1] == 0x2212 && flash->pid[2] == 0x2200) ?
                          0x55 : CFI_AMD_UNLOCK1_ADDR;
    bool query_command = value == CFI_AMD_CMD_CFI_QUERY &&
        cfi_amd_unlock_addr_is(chip_state, offset, query_addr);""")
    # C60 FW27 contains a dedicated LV128ML (2212) test. Its original
    # RAM thunk reads word index 4 in autoselect and expects manufacturer 1.
    # This is an empirical compatibility hypothesis; the datasheet lists
    # index 0, not this mirror. Preserve all other chips/indexes.
    anchor="    switch (index) {\n        case CFI_AMD_AUTOSELECT_MANUFACTURER:"
    s=once(s,anchor,"""    if (flash->vid == 0x0001 && flash->pid[0] == 0x227E &&
        flash->pid[1] == 0x2212 && flash->pid[2] == 0x2200 &&
        flash->c166_byte_writes && index == 4) {
        return flash->vid;
    }
"""+anchor)
    # Older LV128ML has a single 256-byte customer lockable SecSi area,
    # not the PRI 1.4 dual region or DYB indicator bits.
    anchor="    flash->chip_parts = g_new(CFIFlashChipPart, 1);"
    s=once(s,anchor,"""    if (flash->vid == 0x0001 && flash->pid[0] == 0x227E &&
        flash->pid[1] == 0x2212 && flash->pid[2] == 0x2200) {
        flash->otp1 = (CFIFlashOtp) { .addr = 0, .size = 256 };
    }
"""+anchor)
    anchor="            uint16_t indicator = flash->chip->indicator_bits & ~CFI_AMD_INDICATOR_CUSTOMER_LOCKED;"
    s=once(s,anchor,"""            if (flash->vid == 0x0001 && flash->pid[0] == 0x227E &&
                flash->pid[1] == 0x2212 && flash->pid[2] == 0x2200) {
                return flash->chip->indicator_bits;
            }
"""+anchor)
    p.write_text(s)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
