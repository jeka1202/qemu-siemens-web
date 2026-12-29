#!/usr/bin/env python3
"""Install PMB7850 PCL FLASHIN and opt-in real flash command write gating.
The PCL's public enable fields come from egold-dev generated PMB7850
register definitions. Reset/readback are clearly experimental. Ordinary
boards keep existing behavior unless the flash's explicit gate input is
wired; this implementation only inhibits writes and does not bypass locks.
"""
from pathlib import Path
import sys

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError(f"Missing or ambiguous anchor {a!r}")
    return s.replace(a,b,1)

def apply(root):
    p=root/"hw/ifx16/soc/chips.c";s=p.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    s=once(s,a,"""static const C166ChipMmio pmb7850_pcl_mmio[] = {
    { 0x00, 0xF13E },
};
"""+a+'\n    { "PCL", "pmb7850-pcl", "", pmb7850_pcl_mmio, ARRAY_SIZE(pmb7850_pcl_mmio), NULL, 0 },')
    a="static const C166ChipDedicatedPin pmb7850_dedicated_pins[] = {"
    s=once(s,a,a+"""
    { "PCL_CS0_WRITE_ALLOWED", "PCL", "CS0_WRITE_ALLOWED" },
    { "PCL_CS1_WRITE_ALLOWED", "PCL", "CS1_WRITE_ALLOWED" },
""")
    p.write_text(s)
    p=root/"hw/ifx16/meson.build";s=p.read_text()
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    s=once(s,a,a+"\n  'pcl/pmb7850_pcl.c',");p.write_text(s)
    dst=root/"hw/ifx16/pcl/pmb7850_pcl.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_pcl.c").read_text())
    p=root/"hw/block/cfi-flash/cfi-flash.h";s=p.read_text()
    a="    bool writable;"
    s=once(s,a,a+"\n    bool pcl_write_gate;\n    bool pcl_write_allowed;");p.write_text(s)
    p=root/"hw/block/cfi-flash/cfi-flash.c";s=p.read_text()
    a='#include "hw/core/qdev-properties.h"'
    s=once(s,a,'#include "hw/core/irq.h"\n'+a)
    a="""static void cfi_flash_io_write(void *opaque, hwaddr part_offset, uint64_t value, uint32_t size) {
    CFIFlashPart *p = opaque;
    uint32_t offset = p->offset + part_offset;"""
    s=once(s,a,a+"""

    if (p->flash->pcl_write_gate && !p->flash->pcl_write_allowed) {
        /* Physical write-enable inhibition: no command cycle delivered.
         * Array reads and existing internal flash protections unaffected. */
        DEBUG_LOG(&p->flash->dbg, "egold-pcl-blocked-write\\n");
        return;
    }""")
    a='    DEFINE_PROP_BOOL("dyb-protected", CFIFlashState, dyb_protected, false),'
    s=once(s,a,a+'\n    DEFINE_PROP_BOOL("pcl-write-gate", CFIFlashState, pcl_write_gate, false),')
    a="static const TypeInfo cfi_flash_info = {"
    s=once(s,a,"""static void cfi_flash_pcl_write_allowed(void *opaque, int _n, int level)
{
    CFIFlashState *flash = CFI_FLASH(opaque);
    flash->pcl_write_allowed = level != 0;
}
static void cfi_flash_instance_init(Object *obj)
{
    qdev_init_gpio_in_named(DEVICE(obj), cfi_flash_pcl_write_allowed,
                            "PCL_WRITE_ALLOWED", 1);
}

"""+a)
    a="    .instance_size  = sizeof(CFIFlashState),"
    s=once(s,a,a+"\n    .instance_init  = cfi_flash_instance_init,")
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
