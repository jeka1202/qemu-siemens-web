#!/usr/bin/env python3
"""Add read-only C166 execution/interrupt status to HMP. No guest behavior change."""
import pathlib,sys
p=pathlib.Path(sys.argv[1])/"target/c166/cpu.c"
s=p.read_text()
a='#include "qemu/qemu-print.h"'
assert s.count(a)==1
s=s.replace(a,a+'\n#include "qemu/timer.h"')
a='static void c166_cpu_dump_state(CPUState *cs, FILE *f, int _flags) {\n    CPUC166State *env = cpu_env(cs);'
assert s.count(a)==1
s=s.replace(a,a+'''
    qemu_fprintf(f, "C166DIAG power=%u halted=%u pending=%u level=%u vector=%u pec=%u hard=%u exit=%u virtual_ns=%" PRId64 "\\n",
                 (unsigned)env->power_state,(unsigned)cs->halted,
                 (unsigned)env->irq.is_pending,(unsigned)env->irq.level,
                 (unsigned)env->irq.vector,(unsigned)env->irq.is_pec,
                 (unsigned)cpu_test_interrupt(cs, CPU_INTERRUPT_HARD),
                 (unsigned)qatomic_read(&cs->exit_request),
                 qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
''')
# C166 TCG already saves exact guest PC as instruction-start word 0.
# Expose it for debug-channel CPU IO context, with no register or code data.
a='static void c166_restore_state_to_opc(CPUState *cs, const TranslationBlock *_tb, const uint64_t *data) {'
assert s.count(a)==1
s=s.replace(a,'''static void c166_get_io_context(CPUState *cs, const uint64_t *data,
                                uint64_t *pc, uint64_t *lr) {
    *pc = data[0];
    *lr = 0; /* C166 has no link register. */
}

'''+a)
a='    .restore_state_to_opc = c166_restore_state_to_opc,'
assert s.count(a)==1
s=s.replace(a,a+'\n    .get_io_context = c166_get_io_context,')
# Attribute CPU accesses for debug context; PEC/DMA continues to use unspecified attributes.
a='    tlb_set_page(cs, page, phys, prot, mmu_idx, TARGET_PAGE_SIZE);'
assert s.count(a)==1
s=s.replace(a,'    tlb_set_page_with_attrs(cs, page, phys, (MemTxAttrs){0}, prot, mmu_idx, TARGET_PAGE_SIZE);')
p.write_text(s)
# Narrow hardware-address markers for this isolated C166 diagnostic. Ordinary
# debug logging is still controlled by the existing debug-channel setting.
p=pathlib.Path(sys.argv[1])/"system/debug-channel.c"
s=p.read_text()
a='    bool has_context = debug_get_io_context(attrs, &pc, &lr);'
assert s.count(a)==1
s=s.replace(a,a+'''
    if (has_context && current_cpu && object_dynamic_cast(OBJECT(current_cpu), "c166-cpu")) {
        uint64_t physical = memory_region_to_absolute_addr(d->mr, addr);
        if (physical >= 0xe000 && physical <= 0xffff) {
            qemu_log_mask(LOG_GUEST_ERROR, "egold-io-address pc=%" PRIx64 " addr=%" PRIx64 " rw=%c\\n",
                          pc, physical, is_write ? 'W' : 'R');
        }
        /* MC60 FW10 observed error-report sites only. The value is the
         * public CC7 diagnostic/status code, not arbitrary guest data. */
        if (physical == 0xfe8e && is_write &&
            (pc == 0x9d95d4 || pc == 0x9b5582)) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-mc60-status pc=%" PRIx64 " code=%04x\\n",
                pc, (unsigned)(value & 0xffff));
        }
        if (physical == 0xffd0 && !is_write && pc == 0xa0a5c0) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-p7-input pc=%" PRIx64 " flags=%04x\\n",
                pc, (unsigned)(value & 0xffff));
        }
        /* Fixed public control-register allowlist, no mailbox or RAM payloads. */
        switch (physical) {
        case 0xffcc: case 0xffce:
        case 0xffd6: case 0xf134: case 0xf136:
        case 0xf1c0: case 0xf1da: case 0xff94:
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-exi-control pc=%" PRIx64 " reg=%" PRIx64 " rw=%c flags=%04x\\n",
                pc, physical, is_write ? 'W' : 'R', (unsigned)(value & 0xffff));
            break;
        }
    }
''')
p.write_text(s)

# Optional diagnostic emits a region class, never the effective guest address
# or value. Restrict to the already observed B102 execution interval only.
base=pathlib.Path(sys.argv[1])/"target/c166"
p=base/"helper.h"
s=p.read_text()
s+='\nDEF_HELPER_4(egold_region, void, env, i32, i32, i32)\n'
p.write_text(s)
p=base/"op_helper.c"
s=p.read_text()
a='#include "qemu/main-loop.h"'
assert s.count(a)==1
s=s.replace(a,a+'\n#include "qemu/log.h"\n#include "qemu/rcu.h"\n#include "system/address-spaces.h"')
s+='''
/* Region-only observation. No raw guest address or memory content is logged. */
void HELPER(egold_region)(CPUC166State *env, uint32_t address,
                         uint32_t site, uint32_t write) {
    const char *region;
    if (address >= 0xe000 && address <= 0xffff) {
        region = "onchip-io-iram";
    } else if (address < 0x10000) {
        region = "low-64k";
    } else if (address < 0x100000) {
        region = "low-1m";
    } else if (address < 0x200000) {
        region = "1m-2m";
    } else if (address < 0x300000) {
        region = "2m-3m";
    } else if (address < 0x800000) {
        region = "3m-8m";
    } else {
        region = "8m-16m";
    }
    /* Resolve real virtual hardware backing under the normal RCU guard.
     * Do not read memory or publish region names, offsets, or actual addresses. */
    RCU_READ_LOCK_GUARD();
    hwaddr xlat, len = 1;
    MemoryRegion *mr = address_space_translate(&address_space_memory,
        address & C166_ADDR_MASK, &xlat, &len, write != 0, MEMTXATTRS_UNSPECIFIED);
    const char *name = memory_region_name(mr);
    const char *backing = "other-mmio";
    if (name && (strstr(name, "PSRAM") || strstr(name, "psram"))) {
        backing = "psram";
    } else if (name && (strstr(name, "FLASH") || strstr(name, "flash"))) {
        backing = "nor";
    } else if (name && (strstr(name, "SRAM") || strstr(name, "sram") ||
                       strstr(name, "IRAM") || strstr(name, "iram"))) {
        backing = "onchip-ram";
    } else if (name && strstr(name, "c166-ebu.window")) {
        backing = "ebu-open-bus";
    } else if (name && strstr(name, "unassigned")) {
        backing = "unassigned";
    } else if (memory_region_is_ram(mr)) {
        backing = "other-ram";
    }
    qemu_log_mask(LOG_GUEST_ERROR, "egold-data-region pc=%06x region=%s rw=%c backing=%s\\n",
                  site, region, write ? 'W' : 'R', backing);

}
'''
p.write_text(s)
p=base/"translate.c"
s=p.read_text()
a='/* An operand of an instruction, its address can be odd. */'
assert s.count(a)==1
s=s.replace(a,'''static void egold_diag_region(DisasContext *ctx, TCGv_i32 address, bool write) {
    if (ctx->pc >= 0xb52000 && ctx->pc <= 0xb53400) {
        gen_helper_egold_region(tcg_env, address, tcg_constant_i32(ctx->pc),
                                tcg_constant_i32(write));
    }
}

'''+a)
for signature,write in (
    ("static TCGv_i32 load_operand(DisasContext *ctx, TCGv_i32 addr, bool is_byte) {","false"),
    ("static TCGv_i32 load_direct_operand(DisasContext *ctx, TCGv_i32 addr, bool is_byte) {","false"),
    ("static void store_operand(DisasContext *ctx, TCGv_i32 addr, TCGv_i32 value, bool is_byte) {","true"),
):
    assert s.count(signature)==1
    s=s.replace(signature,signature+"\n    egold_diag_region(ctx, addr, "+write+");")
p.write_text(s)

# Narrow M55 observed hardware input diagnostic. Record only the public GPIO
# pin selected by an executed bit read at the already observed P7 access.
# Do not log instruction bytes, destination, jump target, or vendor code.
p=base/"helper.h";s=p.read_text()
s+='\nDEF_HELPER_3(egold_p7_bit, void, i32, i32, i32)\n'
p.write_text(s)
p=base/"op_helper.c";s=p.read_text()
s+='''
void HELPER(egold_p7_bit)(uint32_t site, uint32_t bit, uint32_t level) {
    qemu_log_mask(LOG_GUEST_ERROR, "egold-p7-bit pc=%06x bit=%u level=%u\\n",
                  site, bit, !!level);
}
'''
p.write_text(s)
p=base/"translate.c";s=p.read_text()
a="    return test_flag(cond, extract_bit(load_short(ctx, decode_bitoff(ctx, bitoff)), bit));"
assert s.count(a)==1
s=s.replace(a,'''    ShortOperand operand = decode_bitoff(ctx, bitoff);
    TCGv_i32 selected = extract_bit(load_short(ctx, operand), bit);
    if (!operand.is_gpr && operand.addr == 0xffd0 && ctx->pc == 0xa0a5c0) {
        gen_helper_egold_p7_bit(tcg_constant_i32(ctx->pc),
                                tcg_constant_i32(bit), selected);
    }
    return test_flag(cond, selected);''')
p.write_text(s)
