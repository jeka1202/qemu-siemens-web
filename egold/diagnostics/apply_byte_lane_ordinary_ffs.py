#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify an ordinary CFI source only inside corroborated FFS geometry.

The runner passes ephemeral ranges of independently corroborated ordinary
blocks, never their contents. Bit 128 is a mutually exclusive FFS marker
in this mode; all original runtime-touch tests retain their old meaning.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/block/cfi-flash/cfi-flash.c"
s=p.read_text()
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
anchor="unsigned egold_cfi_literal_relation(const MemoryRegion *mr,hwaddr part_offset,uint64_t literal_offset)"
once(anchor,r'''
typedef struct { uint64_t begin, end; } EGoldFfsRange;
static unsigned egold_cfi_ffs_origin(CFIFlashState *flash,
                                    CFIFlashPart *part, hwaddr part_offset)
{
    static bool initialized, present, valid;
    static EGoldFfsRange ranges[8];
    static unsigned n;
    if (!initialized) {
        initialized=true;
        const char *cursor=g_getenv("EGOLD_LANE_FFS_RANGES");
        present=cursor && *cursor;
        valid=present;
        while (valid && *cursor) {
            char *end=NULL;
            uint64_t start=g_ascii_strtoull(cursor,&end,10);
            if (end==cursor || *end!=':' || n==G_N_ELEMENTS(ranges)) {
                valid=false;
                break;
            }
            cursor=end+1;
            uint64_t stop=g_ascii_strtoull(cursor,&end,10);
            if (end==cursor || (*end && *end!=',') ||
                start>=stop || stop>0x800000 ||
                (start&0x7fff) || (stop&0x7fff) ||
                (n && start<ranges[n-1].end)) {
                valid=false;
                break;
            }
            ranges[n++]=(EGoldFfsRange){start,stop};
            cursor=*end?end+1:end;
        }
        if (!n)
            valid=false;
    }
    if (!present)
        return egold_cfi_touch_origin(part,part_offset);
    if (!valid || egold_touch_enabled() || part_offset>=part->size)
        return 16;
    uint64_t off=(uint64_t)flash->offset+part->offset+part_offset;
    for (unsigned i=0;i<n;i++)
        if (off>=ranges[i].begin && off<ranges[i].end)
            return 128;
    return 0;
}
'''+anchor)
once("unsigned touch=egold_cfi_touch_origin(part,part_offset);",
     "unsigned touch=egold_cfi_ffs_origin(flash,part,part_offset);")
p.write_text(s)
