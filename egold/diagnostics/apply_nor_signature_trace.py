#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Bounded public command-decode and CPU data-route observations.

Only for the single-flash, single-vCPU C55 experiment. The C166 data
observer gets an address, never a payload. Resolve the backing region
without a bus access, including ROMD loads missed by MMIO counters.
"""
from pathlib import Path
import sys


def change(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError("pinned signature observer anchor missing")
    return source.replace(old, new, 1)


def apply(root):
    path = root / "hw/block/cfi-flash/intel.c"
    s = path.read_text()
    assert "EGOLD_ST_X16_SIGNATURE" in s and "egold_first_buffer_eligible" in s
    a = '#include "qemu/osdep.h"'
    s = change(s, a, a + '\n#include "qemu/rcu.h"\n#include "system/address-spaces.h"')
    a = "static uint32_t cfi_intel_query_read(CFIIntelPart *ip, uint32_t offset) {"
    s = change(s, a, r'''
/* A window ends on the next write to the chip. The first 16 attempts
 * each allow one event per source class, independent of polling volume. */
static CFIFlashPart *egold_sig_part;
static unsigned egold_sig_windows, egold_sig_seen;

static void egold_sig_class(unsigned category)
{
    if (egold_sig_seen & (1u << category)) {
        return;
    }
    egold_sig_seen |= 1u << category;
    qemu_log_mask(LOG_GUEST_ERROR, "egold-nor-sig-read category=%u\n", category);
}

void egold_c55_signature_cpu_read(uint32_t address);
void egold_c55_signature_cpu_read(uint32_t address)
{
    CFIFlashPart *p = egold_sig_part;
    if (!p) {
        return;
    }
    RCU_READ_LOCK_GUARD();
    hwaddr xlat = 0, len = 1;
    MemoryRegion *mr = address_space_translate(&address_space_memory, address,
        &xlat, &len, false, MEMTXATTRS_UNSPECIFIED);
    if (mr != &p->mem) {
        return;
    }
    /* Public manufacturer/device locations or a single undifferentiated
     * other class. Neither the index nor the loaded data is recorded. */
    uint32_t index = ((xlat + p->offset) >> 1) & CFI_INDEX_MASK;
    unsigned kind = index == CFI_INTEL_ID_MANUFACTURER_CODE ? 0 :
                    index == CFI_INTEL_ID_DEVICE_CODE ? 1 : 2;
    egold_sig_class((p->read_array ? 3 : 0) + kind);
    if (memory_region_is_romd(mr)) {
        egold_sig_class(6);
    }
}
''' + a)
    a = "    bool valid_command = false;"
    s = change(s, a, a + r'''
    bool egold_raw_signature = size == 2 &&
        (value & 0xff) == CFI_INTEL_CMD_READ_DEVICE_IDENTIFIER;
    bool egold_wide_signature = egold_raw_signature && (value & 0xff00);
    if (egold_sig_part == p) {
        egold_sig_part = NULL;
    }
''')
    # The idle arm is reached after the model's busy handling and both
    # vendor-specific command decoders. Use its actual declaration check.
    a = "        if (!cfi_intel_command_is_declared(p->flash, value)) {"
    s = change(s, a, r'''        bool declared = cfi_intel_command_is_declared(p->flash, value);
        if (egold_raw_signature && egold_sig_windows < 16 &&
            egold_first_buffer_eligible(p) &&
            g_strcmp0(g_getenv("EGOLD_NOR_SIGNATURE_TRACE"), "1") == 0) {
            egold_sig_part = p;
            egold_sig_windows++;
            egold_sig_seen = 0;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-nor-sig ns=%" PRId64 " wide=%u declared=%u phase=%u\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),
                (unsigned)egold_wide_signature, (unsigned)declared,
                !egold_first_buffer_seen ? 0u : egold_first_buffer_part ? 1u : 2u);
        }
        if (!declared) {''')
    for i, name in enumerate(("MANUFACTURER", "DEVICE")):
        a = "            case CFI_INTEL_ID_" + name + "_CODE:"
        s = change(s, a, a + f"\n                if (egold_sig_part == p) egold_sig_class({7+i});")
    # Preserve the existing timing test and command stream, allowing one
    # public/other indication per command even on a full block scan.
    a = "    if(egold_first_buffer_seen || !egold_first_buffer_eligible(p) || egold_before_buffer_count>=64)return;"
    s = change(s, a, a + '''
    static unsigned query_seen;
    if (category == 19 || category == 20) {
        if (query_seen & (1u << category)) return;
        query_seen |= 1u << category;
    } else {
        query_seen = 0;
    }
''')
    path.write_text(s)
    path = root / "target/c166/op_helper.c"
    s = path.read_text()
    a = "void HELPER(egold_public_literal_read)(uint32_t address,uint32_t width,uint32_t data)\n{"
    s = change(s, a, "void egold_c55_signature_cpu_read(uint32_t address);\n" + a +
               "\n    egold_c55_signature_cpu_read(address);")
    path.write_text(s)


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
