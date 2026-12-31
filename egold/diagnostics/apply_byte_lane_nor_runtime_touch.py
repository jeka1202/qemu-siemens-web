#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in ordinary CFI array-touch bitmap for bounded origin diagnostics.

Observe only existing backing-array change callbacks. No memory contents,
protected state, guest addresses, or condition outcomes are emitted. A touch
means an ordinary operation reached the callback, not a changed bit value.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/block/cfi-flash/cfi-flash.c"
s=p.read_text()
def once(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b,1)
anchor="void cfi_flash_array_changed(CFIFlashPart *p, uint32_t storage_offset, uint32_t size) {"
once(anchor,r'''
enum { EGOLD_TOUCH_PARTS=8, EGOLD_TOUCH_MAX_BYTES=16*1024*1024 };
typedef struct {
    CFIFlashPart *part;
    uint8_t *bits;
} EGoldTouchMap;
static EGoldTouchMap egold_touch_maps[EGOLD_TOUCH_PARTS];
static bool egold_touch_incomplete;
static bool egold_touch_enabled(void)
{
    static bool initialized, enabled;
    if (!initialized) {
        const char *flag=g_getenv("EGOLD_LANE_RUNTIME_TOUCH");
        const char *taint=g_getenv("EGOLD_BYTE_TAINT");
        enabled=flag && !strcmp(flag,"1") && taint && !strcmp(taint,"1");
        initialized=true;
    }
    return enabled;
}
static void egold_cfi_note_array_touch(CFIFlashPart *p, uint32_t off,
                                      uint32_t size)
{
    if (!egold_touch_enabled() || !size)
        return;
    if (p->size>EGOLD_TOUCH_MAX_BYTES || off>p->size || size>p->size-off) {
        egold_touch_incomplete=true;
        return;
    }
    EGoldTouchMap *map=NULL;
    for (unsigned i=0;i<EGOLD_TOUCH_PARTS;i++) {
        if (egold_touch_maps[i].part==p || !egold_touch_maps[i].part) {
            map=&egold_touch_maps[i];
            break;
        }
    }
    if (!map) {
        egold_touch_incomplete=true;
        return;
    }
    if (!map->part) {
        map->bits=g_try_malloc0((p->size+7)/8);
        if (!map->bits) {
            egold_touch_incomplete=true;
            return;
        }
        map->part=p;
    }
    uint32_t end=off+size;
    while (off<end && (off&7)) {
        map->bits[off>>3]|=1u<<(off&7);
        off++;
    }
    uint32_t words=(end-off)/8;
    if (words) {
        memset(map->bits+(off>>3),0xff,words);
        off+=words*8;
    }
    while (off<end) {
        map->bits[off>>3]|=1u<<(off&7);
        off++;
    }
}
static unsigned egold_cfi_touch_origin(CFIFlashPart *p, hwaddr off)
{
    if (!egold_touch_enabled())
        return 0;
    if (off>=p->size || p->size>EGOLD_TOUCH_MAX_BYTES)
        return 16;
    for (unsigned i=0;i<EGOLD_TOUCH_PARTS;i++) {
        EGoldTouchMap *map=&egold_touch_maps[i];
        if (map->part==p && (map->bits[off>>3]&(1u<<(off&7))))
            return 128;
    }
    return egold_touch_incomplete?16:0;
}
'''+anchor+"\n    egold_cfi_note_array_touch(p, storage_offset, size);")
once("        uint64_t off=(uint64_t)part->offset+part_offset;\n        if(off>=literal_offset&&off-literal_offset<14)return 1;\n        if((off>>12)==(literal_offset>>12))return 2;\n        if((off>>16)==(literal_offset>>16))return 4;\n        return 8;",
     "        uint64_t off=(uint64_t)part->offset+part_offset;\n        unsigned touch=egold_cfi_touch_origin(part,part_offset);\n        if(off>=literal_offset&&off-literal_offset<14)return 1|touch;\n        if((off>>12)==(literal_offset>>12))return 2|touch;\n        if((off>>16)==(literal_offset>>16))return 4|touch;\n        return 8|touch;")
p.write_text(s)
