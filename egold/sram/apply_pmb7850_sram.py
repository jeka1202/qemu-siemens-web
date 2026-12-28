#!/usr/bin/env python3
"""PMB7850 internal SRAM overlays, based on physical C60 RAM-map tests.

Reference: siemens-mobile-hacks/egold-dev unit/ram-map/test.c
commit 36b50f198be6b5c96657ab8e8f015e04610c241f.
ROMS1 switches only the first 32 KiB (2 KiB ROM + 30 KiB SRAM).
The upper bank 0x18000..0x4ffff stays fixed. ROMEN gates both SRAM banks.
This does not implement the unrelated F200..F5FF core IRAM extension.
"""
import argparse
from pathlib import Path
def once(src,old,new):
    if src.count(old)!=1: raise RuntimeError(f"source anchor {old!r} missing or ambiguous")
    return src.replace(old,new,1)
def apply(qemu):
    p=qemu/"hw/ifx16/soc/soc.c"
    s=p.read_text(encoding="utf-8")
    s=once(s,"    MemoryRegion brom;","    MemoryRegion brom;\n    MemoryRegion sram_low;\n    MemoryRegion sram_high;")
    s=once(s,"    memory_region_set_enabled(&soc->brom, level);","""    memory_region_transaction_begin();
    memory_region_set_enabled(&soc->brom, level);
    if (C166_SOC_GET_CLASS(soc)->chip == &pmb7850_chip) {
        memory_region_set_enabled(&soc->sram_low, level);
        memory_region_set_enabled(&soc->sram_high, level);
    }
    memory_region_transaction_commit();""")
    s=once(s,"    memory_region_set_address(&soc->brom, level ? base + SEGMENT_SIZE : base);","""    uint32_t rom_base = level ? base + SEGMENT_SIZE : base;
    memory_region_transaction_begin();
    memory_region_set_address(&soc->brom, rom_base);
    if (C166_SOC_GET_CLASS(soc)->chip == &pmb7850_chip) {
        memory_region_set_address(&soc->sram_low, rom_base + 0x800);
    }
    memory_region_transaction_commit();""")
    anchor="    qdev_connect_gpio_out_named(cpu, \"ROMEN\", 0, qemu_allocate_irq(soc_enable_brom, soc, 0));"
    s=once(s,anchor,"""    /* PMB7850 physical C60 RAM-map tests: ROMS1 moves the first
     * 32 KiB window only. The remaining internal SRAM stays fixed. */
    if (chip == &pmb7850_chip) {
        if (!memory_region_init_ram(&soc->sram_low, OBJECT(soc),
                                    "pmb7850.sram-low", 0x7800, errp) ||
            !memory_region_init_ram(&soc->sram_high, OBJECT(soc),
                                    "pmb7850.sram-high", 0x38000, errp)) {
            return false;
        }
        memory_region_add_subregion_overlap(&soc->memory, chip->brom_base + 0x800,
                                            &soc->sram_low, 1);
        memory_region_add_subregion_overlap(&soc->memory, 0x18000,
                                            &soc->sram_high, 1);
    }
"""+anchor)
    p.write_text(s,encoding="utf-8")
if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("qemu",type=Path);apply(a.parse_args().qemu)
