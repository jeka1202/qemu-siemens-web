#!/usr/bin/env python3
"""Narrow hardware-only C55 observation, no control changes.
Report PMIC input transitions, intervals and known public CC7 status codes.
Do not log firmware bytes, identity data, EEPROM, or arbitrary register values.
"""
from pathlib import Path
import sys

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError(f"Missing or ambiguous anchor: {a}")
    return s.replace(a,b,1)

def apply(root):
    p=root/"hw/pmic/d0950/d0950.c";s=p.read_text()
    a="    s->watchdog_level = level != 0;"
    s=once(s,a,a+"""
    DEBUG_LOG(&s->dbg,
              "egold-watchdog-edge virtual_ns=%" PRId64 " interval_ns=%" PRId64 " level=%u running=%u\\n",
              now, is_running ? now - s->watchdog_edge_ns : -1,
              (unsigned)s->watchdog_level, (unsigned)is_running);
""")
    # Trace only public PMIC register number, access class and virtual time.
    # No register values, no modeled behavior change.
    a="    DEBUG_IO_READ(&s->dbg, s->reg, 1, value);"
    s=once(s,a,a+"""
    const char *kind = s->reg == D0950_IRQ_STATUS_1 || s->reg == D0950_IRQ_STATUS_2 ? "irq" :
        s->reg == D0950_CHARGE_STATUS ? "charge" : s->reg < D0950_REGS ? "register" : "outside";
    DEBUG_LOG(&s->dbg, "egold-pmic-access virtual_ns=%" PRId64 " rw=R reg=%02x category=%s\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)s->reg, kind);
""")
    a="    DEBUG_IO_WRITE(&s->dbg, s->reg, 1, data);"
    s=once(s,a,a+"""
    const char *kind = s->reg == D0950_IRQ_MASK_1 || s->reg == D0950_IRQ_MASK_2 ? "irq" :
        s->reg == D0950_CHARGE_STATUS ? "charge" : s->reg < D0950_REGS ? "register" : "outside";
    DEBUG_LOG(&s->dbg, "egold-pmic-access virtual_ns=%" PRId64 " rw=W reg=%02x category=%s\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)s->reg, kind);
""")
    # Distinguish guest-selected register pointer from inferred auto-increment.
    a="        s->reg = data;\n        s->is_reg_selected = true;"
    s=once(s,a,a+"""
        DEBUG_LOG(&s->dbg, "egold-pmic-pointer virtual_ns=%" PRId64 " reg=%02x\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)s->reg);
""")
    a="    D0950(OBJECT(target))->is_reg_selected = false;"
    s=once(s,a,a+"""
    D0950State *s = D0950(OBJECT(target));
    DEBUG_LOG(&s->dbg, "egold-pmic-bus virtual_ns=%" PRId64 " event=%u\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)_event);
""")
    p.write_text(s)
    # Native PMB7850 I2C receive-buffer access. This observes instruction
    # location only; no byte value is logged or changed.
    p=root/"hw/ifx16/i2c/i2c.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    s=once(s,a,a+"""
#include "qemu/log.h"
#include "qemu/timer.h"
#include "system/tcg.h"
#include "hw/core/cpu.h"
#ifdef CONFIG_TCG
#include "accel/tcg/cpu-loop.h"
#endif
""")
    a="""        case I2C_RXB:
            return p->rxb;"""
    s=once(s,a,"""        case I2C_RXB: {
            uint64_t pc = 0, lr = 0;
            bool has_pc = false;
#ifdef CONFIG_TCG
            if (tcg_enabled() && current_cpu) {
                has_pc = cpu_get_io_context(current_cpu, &pc, &lr);
            }
#endif
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-i2c-rxb virtual_ns=%" PRId64 " pc_valid=%u pc=%" PRIx64 "\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)has_pc, has_pc ? pc : 0);
            return p->rxb;
        }""")
    p.write_text(s)
    p=root/"system/debug-channel.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    s=once(s,a,a+'\n#include "qemu/timer.h"')
    # Observe address translation and context availability at the actual
    # debug MemoryRegion wrapper for this device, before CPU-only filtering.
    # No value/payload is recorded here; offsets are public device registers.
    a="    bool has_context = debug_get_io_context(attrs, &pc, &lr);"
    s=once(s,a,a+"""
    if (g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") == 0 &&
        g_strcmp0(object_get_typename(memory_region_owner(d->mr)),
                  "pmb7850-mailbox") == 0) {
        static unsigned route_count;
        static unsigned mapped_count;
        hwaddr actual = memory_region_to_absolute_addr(d->mr, addr);
        hwaddr off = d->offset + addr;
        hwaddr mapped = 0;
        if (has_context && size == 2) {
            if (off == 0 && actual == 0x06) {
                mapped = 0xe806;
            } else if (off == 2 && actual == 0x3a) {
                mapped = 0xef3a;
            } else if (off == 4 && actual == 0x3e) {
                mapped = 0xef3e;
            }
        }
        /* Private selected MMIO trace. A direct record avoids the
         * downstream SFR-only diagnostic filter. Raw route stays separate.
         * No guest memory or bus behavior is altered. */
        if (mapped && mapped_count < 16384) {
            ++mapped_count;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-mmio ns=%" PRId64 " pc=%" PRIx64 " addr=%" PRIx64
                " width=%u rw=%c value=%" PRIx64 "\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), pc, (uint64_t)mapped,
                size, is_write ? 'W' : 'R', value);
        } else if (mapped && mapped_count == 16384) {
            ++mapped_count;
            qemu_log_mask(LOG_GUEST_ERROR, "egold-mmio truncated\\n");
        }
        if (route_count < 16384) {
            ++route_count;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-mbox-route ns=%" PRId64 " addr=%" PRIx64
                " off=%" PRIx64 " width=%u rw=%c ctx=%u unspecified=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),
                (uint64_t)memory_region_to_absolute_addr(d->mr, addr),
                (uint64_t)(d->offset + addr), size, is_write ? 'W' : 'R',
                (unsigned)has_context, (unsigned)attrs.unspecified);
        } else if (route_count == 16384) {
            ++route_count;
            qemu_log_mask(LOG_GUEST_ERROR, "egold-mbox-route truncated\\n");
        }
    }
""")
    a="        /* MC60 FW10 observed error-report sites only."
    # Preserve earlier diagnostics. Narrow trace is enabled externally only
    # for the virtual CAPCOM1 device; only known CC7 diagnostic codes emitted.
    if s.count(a)!=1:raise RuntimeError("Existing hardware diagnostic anchor missing")
    at=s.index(a)
    s=s[:at]+"""        /* Opt-in, bounded, CPU-only diagnostic. The raw debug file remains
         * local/temporary. Never include it in a public CI artifact. */
        if ((physical == 0xe806 || physical == 0xef3a ||
             physical == 0xef3e || physical == 0xf1b2 ||
             physical == 0xffd8 || physical == 0xf1d4 ||
             physical == 0xff9a) &&
            (size == 1 || size == 2 || size == 4) &&
            g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") == 0) {
            static unsigned mmio_count;
            if (mmio_count < 65536) {
                ++mmio_count;
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-mmio ns=%" PRId64 " pc=%" PRIx64 " addr=%" PRIx64
                    " width=%u rw=%c value=%" PRIx64 "\\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), pc, physical,
                    size, is_write ? 'W' : 'R', value);
            } else if (mmio_count == 65536) {
                ++mmio_count;
                qemu_log_mask(LOG_GUEST_ERROR, "egold-mmio truncated\\n");
            }
        }
        if (physical == 0xffb2) {
            /* Public SSC control/status fields only, not serial payload. */
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-ssc-control virtual_ns=%" PRId64 " pc=%" PRIx64 " rw=%c en=%u master=%u busy=%u low=%u err=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), pc, is_write ? 'W' : 'R',
                (unsigned)((value >> 15) & 1), (unsigned)((value >> 14) & 1),
                (unsigned)((value >> 12) & 1), (unsigned)(value & 15),
                (unsigned)((value >> 8) & 15));
        }
        if (physical == 0xf0b0 && is_write) {
            qemu_log_mask(LOG_GUEST_ERROR, "egold-ssc-transmit-event virtual_ns=%" PRId64 "\\n",
                          qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
        }
        if (physical == 0xf16c) {
            /* Public compare request/enable and interrupt priority fields. */
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-cc22-ic54 virtual_ns=%" PRId64 " rw=%c enabled=%u pending=%u level=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), is_write ? 'W' : 'R',
                (unsigned)((value>>6)&1), (unsigned)((value>>7)&1),
                (unsigned)((value>>2)&15));
        }
        if (physical == 0xf13e) {
            /* Public PMB7850 PCL_FLASHIN control fields only. No payload. */
            uint32_t flags = value & 0xff;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-pcl-flashin virtual_ns=%" PRId64 " pc=%" PRIx64 " rw=%c cs0_enabled=%u cs1_enabled=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), pc, is_write ? 'W' : 'R',
                (unsigned)((flags & 0x0f) == 0x06),
                (unsigned)((flags & 0xf0) == 0x60));
        }
        if (physical == 0xfe8e && is_write) {
            unsigned code = value & 0xffff;
            if (code == 0 || code == 1 || code == 0xa042 ||
                code == 0x1bb3 || code == 0xff80 || code == 0xe002 ||
                code == 0x7314 || code == 0xb102 || code == 0x0200 ||
                code == 0x7322 || code == 0x0205 || code == 0xe414 ||
                code == 0x0360) {
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-c55-cc7 virtual_ns=%" PRId64 " pc=%" PRIx64 " code=%04x\\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), pc, code);
            }
        }
"""+s[at:]
    p.write_text(s)

    # PMB7850 hwdb records an unknown 1 KiB XBUS RAM at E800. The
    # service manual describes a 512x16 dual-port DSP buffer, but does not
    # establish that address mapping. Capture actual model RAM writes only;
    # direct reads and any bypassed accesses remain outside this source.
    p=root/"hw/ifx16/soc/soc.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    s=once(s,a,a+'\\n#include "qemu/log.h"\\n#include "qemu/timer.h"'.replace("\\n","\n"))
    a="    hwaddr word_offset = offset & ~1;"
    s=once(s,a,a+"""
    if (g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") == 0 &&
        offset < 0x400 && (size == 1 || size == 2)) {
        static unsigned ram_count;
        if (ram_count < 65536) {
            ++ram_count;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-xbus-ram ns=%" PRId64 " off=%" PRIx64 " width=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (uint64_t)offset, size);
        } else if (ram_count == 65536) {
            ++ram_count;
            qemu_log_mask(LOG_GUEST_ERROR, "egold-xbus-ram truncated\\n");
        }
    }
""")
    p.write_text(s)

    # Direct ROM-device reads bypass the model write callback. Observe the
    # ordinary translated CPU data read/write path after the access returns.
    # Narrow range, no payload, no guest PC (env->pc is stale inside a TB).
    # Odd-word helpers and non-TCG bus masters are outside this capture.
    p=root/"target/c166/helper.h";s=p.read_text()
    a="DEF_HELPER_3(store_word, void, env, i32, i32)"
    s=once(s,a,a+"\nDEF_HELPER_4(egold_xram_access, void, env, i32, i32, i32)")
    p.write_text(s)
    p=root/"target/c166/op_helper.c";s=p.read_text()
    a='#include "qemu/osdep.h"'
    s=once(s,a,a+'\n#include "qemu/log.h"\n#include "qemu/timer.h"\n#include "system/address-spaces.h"')
    a="#define MUL_STEPS 5"
    s=once(s,a,"""
void HELPER(egold_xram_access)(CPUC166State *env, uint32_t address,
                             uint32_t width, uint32_t is_write)
{
    static unsigned count;
    uint32_t physical = address & C166_ADDR_MASK;
    if (physical < 0xe800 || physical >= 0xec00 ||
        !c166_cpu_is_xbus_ram(env_archcpu(env), physical)) {
        return;
    }
    if (count < 65536) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-xbus-cpu ns=%" PRId64 " off=%x width=%u rw=%c\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), physical - 0xe800,
            width, is_write ? 'W' : 'R');
    } else if (count == 65536) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-xbus-cpu truncated\\n");
    }
}
"""+a)
    p.write_text(s)
    p=root/"target/c166/translate.c";s=p.read_text()
    a="static TCGv_i32 load_data(TCGv_i32 addr, bool is_byte) {"
    s=once(s,a,"""
static void observe_xram_access(TCGv_i32 addr, bool is_byte, bool is_write) {
    if (g_strcmp0(g_getenv("EGOLD_XRAM_CPU_TRACE"), "1") != 0) {
        return;
    }
    TCGv_i32 region = tcg_temp_new_i32();
    TCGLabel *skip = gen_new_label();
    tcg_gen_andi_i32(region, addr, 0xfffc00);
    tcg_gen_brcondi_i32(TCG_COND_NE, region, 0xe800, skip);
    gen_helper_egold_xram_access(tcg_env, addr,
        tcg_constant_i32(is_byte ? 1 : 2), tcg_constant_i32(is_write));
    gen_set_label(skip);
}
"""+a)
    a="    tcg_gen_qemu_ld_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));"
    s=once(s,a,a+"""
    observe_xram_access(addr, is_byte, false);
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_pmic_watch_read(tcg_env, addr, tcg_constant_i32(is_byte ? 1 : 2));
    }
""")
    a="    tcg_gen_qemu_st_i32(value, addr, MMU_DATA_IDX, operand_memop(is_byte));"
    s=once(s,a,a+"\n    observe_xram_access(addr, is_byte, true);")
    p.write_text(s)

    # Recent executed TB entries before the already observed C55 CC7 B102
    # write site. No guest stack, instruction bytes, operands, or RAM values.
    # Static ring is appropriate for this single-vCPU diagnostic only.
    p=root/"target/c166/helper.h";s=p.read_text()
    a="DEF_HELPER_4(egold_xram_access, void, env, i32, i32, i32)"
    s=once(s,a,a+"\nDEF_HELPER_1(egold_path_record, void, i32)\nDEF_HELPER_2(egold_path_snapshot, void, env, i32)\nDEF_HELPER_5(egold_runtime_edge, void, env, i32, i32, i32, i32)\nDEF_HELPER_3(egold_runtime_flags, void, env, i32, i32)\nDEF_HELPER_5(egold_compare_source, void, env, i32, i32, i32, i32)\nDEF_HELPER_4(egold_gpr_write, void, ptr, i32, i32, i32)\nDEF_HELPER_4(egold_gpr_compare, void, ptr, i32, i32, i32)\nDEF_HELPER_4(egold_first_input, void, env, i32, i32, i32)\nDEF_HELPER_5(egold_mem_store, void, env, i32, i32, i32, i32)\nDEF_HELPER_3(egold_pmic_watch_read, void, env, i32, i32)\nDEF_HELPER_3(egold_mem_insn_begin, void, i32, i32, i32)\nDEF_HELPER_4(egold_mem_source_gpr, void, ptr, i32, i32, i32)\nDEF_HELPER_5(egold_mem_source_address, void, env, i32, i32, i32, i32)\nDEF_HELPER_2(egold_mem_source_sfr, void, i32, i32)\nDEF_HELPER_4(egold_decision_operand, void, ptr, i32, i32, i32)")
    p.write_text(s)
    p=root/"target/c166/op_helper.c";s=p.read_text()
    a="#define MUL_STEPS 5"
    s=once(s,a,"""
#define EGOLD_PATH_CAP 128
static struct {
    uint32_t pc;
    unsigned repeat;
    uint64_t serial;
} egold_path[EGOLD_PATH_CAP];
static unsigned egold_path_next, egold_path_used;
static uint64_t egold_tb_serial;
static uint32_t egold_last_z_pc, egold_last_c_pc;
static uint32_t egold_cmp_pc, egold_cmp_left, egold_cmp_right;
static struct {
    uint64_t serial;
    uint32_t tb, pc, slot, target, z_pc, c_pc, cmp_pc, cmp_left, cmp_right;
} egold_edges[EGOLD_PATH_CAP];
static unsigned egold_edges_next, egold_edges_used;
typedef struct {
    bool valid;
    uint64_t serial, writer_serial;
    uint32_t width, writer_pc, writer_tb, mask;
    uint8_t value[2];
} EGoldDecisionOperand;
static EGoldDecisionOperand egold_decision_operand_latest[2];
#define EGOLD_EARLY_PATH_CAP 16
#define EGOLD_EARLY_TB_CAP 64
static struct {
    uint64_t serial;
    unsigned used, edge_used;
    bool edge_truncated;
    EGoldDecisionOperand decision[2];
    struct { uint32_t pc; unsigned repeat; uint64_t serial; } rows[EGOLD_EARLY_TB_CAP];
    struct { uint64_t serial; uint32_t tb, pc, slot, target, z_pc, c_pc, cmp_pc, cmp_left, cmp_right; } edges[EGOLD_EARLY_TB_CAP];
} egold_early_paths[EGOLD_EARLY_PATH_CAP];
static unsigned egold_early_next, egold_early_used;

static void egold_save_early_path(void)
{
    unsigned i = egold_early_next;
    egold_early_paths[i].serial = egold_tb_serial;
    unsigned used = MIN(egold_path_used, EGOLD_EARLY_TB_CAP);
    egold_early_paths[i].used = used;
    for (unsigned n = 0; n < used; ++n) {
        unsigned j = (egold_path_next + EGOLD_PATH_CAP - used + n) % EGOLD_PATH_CAP;
        egold_early_paths[i].rows[n].pc = egold_path[j].pc;
        egold_early_paths[i].rows[n].repeat = egold_path[j].repeat;
        egold_early_paths[i].rows[n].serial = egold_path[j].serial;
    }
    memcpy(egold_early_paths[i].decision, egold_decision_operand_latest, sizeof(egold_decision_operand_latest));
    egold_early_paths[i].edge_used = 0;
    egold_early_paths[i].edge_truncated = false;
    uint64_t first_serial = used ? egold_early_paths[i].rows[0].serial : egold_tb_serial;
    for (unsigned n = 0; n < egold_edges_used; ++n) {
        unsigned j = (egold_edges_next + EGOLD_PATH_CAP - egold_edges_used + n) % EGOLD_PATH_CAP;
        if (egold_edges[j].serial < first_serial || egold_edges[j].serial > egold_tb_serial) continue;
        unsigned k = egold_early_paths[i].edge_used;
        if (k >= EGOLD_EARLY_TB_CAP) { egold_early_paths[i].edge_truncated = true; break; }
        egold_early_paths[i].edges[k].serial = egold_edges[j].serial;
        egold_early_paths[i].edges[k].tb = egold_edges[j].tb;
        egold_early_paths[i].edges[k].pc = egold_edges[j].pc;
        egold_early_paths[i].edges[k].slot = egold_edges[j].slot;
        egold_early_paths[i].edges[k].target = egold_edges[j].target;
        egold_early_paths[i].edges[k].z_pc = egold_edges[j].z_pc;
        egold_early_paths[i].edges[k].c_pc = egold_edges[j].c_pc;
        egold_early_paths[i].edges[k].cmp_pc = egold_edges[j].cmp_pc;
        egold_early_paths[i].edges[k].cmp_left = egold_edges[j].cmp_left;
        egold_early_paths[i].edges[k].cmp_right = egold_edges[j].cmp_right;
        ++egold_early_paths[i].edge_used;
    }
    egold_early_next = (i + 1) % EGOLD_EARLY_PATH_CAP;
    if (egold_early_used < EGOLD_EARLY_PATH_CAP) ++egold_early_used;
}
static void egold_emit_early_path(unsigned snapshot, uint64_t serial)
{
    unsigned found = EGOLD_EARLY_PATH_CAP, matches = 0;
    for (unsigned n = 0; n < egold_early_used; ++n) {
        unsigned i = (egold_early_next + EGOLD_EARLY_PATH_CAP - 1 - n) % EGOLD_EARLY_PATH_CAP;
        if (egold_early_paths[i].serial == serial) { found = i; ++matches; }
    }
    if (matches != 1) return;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-origin-early-summary snapshot=%u root_serial=%" PRIu64 " entries=%u edges=%u truncated=%u\\n",
        snapshot, serial, egold_early_paths[found].used, egold_early_paths[found].edge_used,
        egold_early_paths[found].edge_truncated);
    for (unsigned n = 0; n < egold_early_paths[found].used; ++n) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-origin-early-entry snapshot=%u root_serial=%" PRIu64 " index=%u pc=%x repeat=%u serial=%" PRIu64 "\\n",
            snapshot, serial, n, egold_early_paths[found].rows[n].pc,
            egold_early_paths[found].rows[n].repeat, egold_early_paths[found].rows[n].serial);
    }
    for (unsigned k = 0; k < 2; ++k) {
        const EGoldDecisionOperand *old = &egold_early_paths[found].decision[k];
        const EGoldDecisionOperand *now = &egold_decision_operand_latest[k];
        if (old->valid && now->valid && old->width == now->width &&
            egold_early_paths[found].used && old->serial >= egold_early_paths[found].rows[0].serial &&
            old->serial <= serial && now->serial > serial && now->serial <= egold_tb_serial) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-decision-compare snapshot=%u root_serial=%" PRIu64 " pc=%x width=%u equal=%u"
                " old_serial=%" PRIu64 " old_mask=%u old_writer_pc=%x old_writer_tb=%x old_writer_serial=%" PRIu64
                " new_serial=%" PRIu64 " new_mask=%u new_writer_pc=%x new_writer_tb=%x new_writer_serial=%" PRIu64 "\\n",
                snapshot, serial, k ? 0x86b0dc : 0xdc9e62, old->width, memcmp(old->value, now->value, old->width) == 0,
                old->serial, old->mask, old->writer_pc, old->writer_tb, old->writer_serial,
                now->serial, now->mask, now->writer_pc, now->writer_tb, now->writer_serial);
        }
    }
    for (unsigned n = 0; n < egold_early_paths[found].edge_used; ++n) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-origin-early-edge snapshot=%u root_serial=%" PRIu64 " index=%u serial=%" PRIu64
            " tb=%x pc=%x slot=%u target=%x zpc=%x cpc=%x cmp_pc=%x cmp_left=%u cmp_right=%u\\n",
            snapshot, serial, n, egold_early_paths[found].edges[n].serial,
            egold_early_paths[found].edges[n].tb, egold_early_paths[found].edges[n].pc,
            egold_early_paths[found].edges[n].slot, egold_early_paths[found].edges[n].target,
            egold_early_paths[found].edges[n].z_pc, egold_early_paths[found].edges[n].c_pc,
            egold_early_paths[found].edges[n].cmp_pc, egold_early_paths[found].edges[n].cmp_left,
            egold_early_paths[found].edges[n].cmp_right);
    }
}


/* Compare only bounded executed TB prefixes around the actual IC41 vector.
 * Prior windows are overwritten; no guest data or complete trace retained. */
#define EGOLD_VECTOR_CAP 4
#define EGOLD_VECTOR_TB_CAP 48
static struct {
    uint64_t start_serial;
    int64_t ns;
    unsigned used;
    bool capped;
    struct { uint32_t pc; unsigned repeat; } entries[EGOLD_VECTOR_TB_CAP];
    unsigned edge_used;
    struct { uint64_t serial; uint32_t tb, pc, slot, target, z_pc, c_pc; } edges[8];
} egold_vector[EGOLD_VECTOR_CAP];
static unsigned egold_vector_next, egold_vector_used;
static uint64_t egold_vector_total;

/* Inspect only the short, already observed caller window. The map keys are
 * internal host backing addresses and never exported. No value is read.
 * The actual translated GPR store path is covered, not arbitrary aliases,
 * PEC, or any helper that accesses register backing memory directly. */
#define EGOLD_GPR_CAP 1024
static struct {
    uintptr_t addr;
    uint64_t write_id;
    uint32_t pc;
    unsigned phase;
} egold_gpr_bytes[EGOLD_GPR_CAP];
static struct {
    bool valid;
    uint64_t serial;
    unsigned phase, width, mask, writer_phase;
    uint32_t pc, writer_pc;
} egold_cmp_probe[4];
static struct { bool valid; uint64_t serial; uint32_t pc, width, region, public_addr; } egold_first_input_probe;
/* Bounded ordinary translated data-store history, no payloads. Compare
 * the effective 24-bit address privately only when the selected input
 * load executes. Equal addresses are not proof of alias identity. */
#define EGOLD_MEM_RING_CAP 16384
/* One additional observed source hop, not a full data-flow graph. */
typedef struct { uint32_t kind, op, source_kind, source_mask, region, public_addr, writer_pc, writer_tb, equality, history; uint64_t writer_serial, history_stores; } EGoldOriginHop;
#define EGOLD_ANCESTRY_CAP 12
typedef struct { unsigned used; EGoldOriginHop rows[EGOLD_ANCESTRY_CAP]; } EGoldAncestry;

static void egold_ancestry_prepend(EGoldAncestry *dest, const EGoldOriginHop *head,
                                   const EGoldAncestry *tail)
{
    if (!head->kind) return;
    dest->used = 1 + MIN(tail->used, EGOLD_ANCESTRY_CAP - 1u);
    dest->rows[0] = *head;
    for (unsigned n = 1; n < dest->used; ++n)
        dest->rows[n] = tail->rows[n - 1];
}
static bool egold_pmic_selected_tb(uint32_t tb)
{
    return (tb >= 0x90a300 && tb < 0x90a800) ||
           (tb >= 0x944400 && tb < 0x944500);
}
static bool egold_pmic_window(uint32_t tb)
{
    int64_t ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    return egold_pmic_selected_tb(tb) && ns >= 389900000 && ns <= 390700000;
}
static bool egold_selected_source_tb(uint32_t tb)
{
    return egold_pmic_selected_tb(tb) || tb == 0x9219b2 || tb == 0xdbbfae || (tb >= 0x921000 && tb < 0x921200) ||
           (tb >= 0x923000 && tb < 0x923800) || (tb >= 0xdc9e00 && tb < 0xdc9f00) || (tb >= 0x86b200 && tb < 0x86b400);
}
/* Exclude architectural pointer updates in postincrement/predecrement
 * instructions: the data source is not the source of those GPR stores. */
static bool egold_single_data_gpr_kind(unsigned kind)
{
    return (kind >= 18 && kind <= 26) || (kind >= 28 && kind <= 35) ||
           (kind >= 37 && kind <= 55);
}
static struct {
    uint32_t address, width, tb, pc, kind, op, src_kind, src_mask, src_pc, src_tb, src_region, src_public, src_equality;
    uint16_t value;
    uint64_t serial, src_serial;
    EGoldOriginHop source_hop;
    EGoldAncestry ancestry;
} egold_mem_stores[EGOLD_MEM_RING_CAP];
static unsigned egold_mem_next, egold_mem_used;
static uint32_t egold_current_tb;
static struct {
    bool valid;
    unsigned mapping, retained, found_mask, same_writer;
    uint32_t writer_tb, writer_pc, writer_kind, src_kind, src_mask, src_pc, src_tb;
    uint64_t writer_serial, src_serial;
    EGoldOriginHop source_hop;
} egold_input_origin;
#define EGOLD_REG_RING_CAP 8192
static struct { uintptr_t addr; uint32_t width, pc, tb; uint8_t value[2]; uint64_t serial; EGoldOriginHop hop; EGoldAncestry ancestry; } egold_reg_stores[EGOLD_REG_RING_CAP];
static unsigned egold_reg_next, egold_reg_used;
/* Actual compared GPR backing bytes, private in-memory equality only. */
void HELPER(egold_decision_operand)(void *bank, uint32_t off, uint32_t width, uint32_t pc)
{
    if (!bank || width<1 || width>2 || off+width>32 || (pc != 0xdc9e62 && pc != 0x86b0dc)) return;
    EGoldDecisionOperand *d=&egold_decision_operand_latest[pc == 0x86b0dc];
    memset(d,0,sizeof(*d));
    d->valid=true;d->serial=egold_tb_serial;d->width=width;
    memcpy(d->value,(uint8_t *)bank+off,width);
    unsigned first=EGOLD_REG_RING_CAP;
    bool same=true;
    for(unsigned b=0;b<width;++b) {
        uintptr_t target=(uintptr_t)bank+off+b;
        for(unsigned n=0;n<egold_reg_used;++n) {
            unsigned i=(egold_reg_next+EGOLD_REG_RING_CAP-1-n)%EGOLD_REG_RING_CAP;
            if(target<egold_reg_stores[i].addr ||
               target-egold_reg_stores[i].addr>=egold_reg_stores[i].width)continue;
            d->mask|=1u<<b;
            if(first==EGOLD_REG_RING_CAP)first=i;
            else if(first!=i)same=false;
            break;
        }
    }
    if(same&&first!=EGOLD_REG_RING_CAP&&d->mask==(1u<<width)-1) {
        d->writer_pc=egold_reg_stores[first].pc;
        d->writer_tb=egold_reg_stores[first].tb;
        d->writer_serial=egold_reg_stores[first].serial;
    }
}

static uint32_t egold_mem_insn_pc, egold_mem_insn_kind, egold_mem_insn_op;
static uint64_t egold_mem_insn_serial;
static struct { uint32_t pc, kind, mask, writer_pc, writer_tb, region, public_addr, equality, history; uint64_t serial, writer_serial, history_stores; EGoldOriginHop hop; EGoldAncestry ancestry; } egold_pending_source;

/* Preserve only the last ordinary store to each actual local-SRAM byte.
 * The sparse bounded table uses canonical flat-region offsets, not the
 * possibly aliased effective address. Nothing in it is emitted verbatim. */
#define EGOLD_SRAM_PAGE_SHIFT 12
#define EGOLD_SRAM_PAGE_SIZE (1u << EGOLD_SRAM_PAGE_SHIFT)
#define EGOLD_SRAM_MAX_PAGES 512
typedef struct {
    uint64_t id, serial;
    uint32_t tb, pc;
    uint8_t value;
} EGoldSramByte;
static EGoldSramByte *egold_sram_pages[EGOLD_SRAM_MAX_PAGES];
static uint64_t egold_sram_store_id;
static bool egold_sram_out_of_range;
/* Selected earlier store provenance is retained independently of the short
 * store ring; exact canonical store ID, not a guessed old instruction. */
#define EGOLD_OLD_STORE_CAP 4096
static struct { uint64_t id; EGoldOriginHop hop; EGoldAncestry ancestry; }
    egold_old_stores[EGOLD_OLD_STORE_CAP];
static unsigned egold_old_next, egold_old_used;


static EGoldSramByte *egold_sram_byte(hwaddr offset, bool allocate)
{
    hwaddr p = offset >> EGOLD_SRAM_PAGE_SHIFT;
    if (p >= EGOLD_SRAM_MAX_PAGES) {
        egold_sram_out_of_range = true;
        return NULL;
    }
    if (allocate && !egold_sram_pages[p])
        egold_sram_pages[p] = g_new0(EGoldSramByte, EGOLD_SRAM_PAGE_SIZE);
    return egold_sram_pages[p] ? &egold_sram_pages[p][offset & (EGOLD_SRAM_PAGE_SIZE - 1)] : NULL;
}

static void egold_record_local_sram(CPUC166State *env, uint32_t addr, uint32_t width,
                                    uint32_t value, uint32_t pc)
{
    hwaddr xlat, len = width;
    C166CPU *cpu = env_archcpu(env);
    RCU_READ_LOCK_GUARD();
    MemoryRegion *mr = address_space_translate(&address_space_memory,
        addr & C166_ADDR_MASK, &xlat, &len, true, MEMTXATTRS_UNSPECIFIED);
    if (mr != cpu->local_memory || !mr || len < width) return;
    ++egold_sram_store_id;
    if (pc == 0x92304e && egold_current_tb == 0x923008 &&
        egold_mem_insn_serial == egold_tb_serial && egold_mem_insn_pc == pc) {
        unsigned i = egold_old_next;
        memset(&egold_old_stores[i], 0, sizeof(egold_old_stores[i]));
        egold_old_stores[i].id = egold_sram_store_id;
        EGoldOriginHop *h = &egold_old_stores[i].hop;
        h->kind = egold_mem_insn_kind;
        h->op = egold_mem_insn_op;
        if (egold_pending_source.serial == egold_tb_serial &&
            egold_pending_source.pc == pc) {
            h->source_kind = egold_pending_source.kind;
            h->source_mask = egold_pending_source.mask;
            h->equality = egold_pending_source.equality;
            h->region = egold_pending_source.region;
            h->public_addr = egold_pending_source.public_addr;
            h->writer_pc = egold_pending_source.writer_pc;
            h->writer_tb = egold_pending_source.writer_tb;
            h->writer_serial = egold_pending_source.writer_serial;
            egold_old_stores[i].ancestry = egold_pending_source.ancestry;
        }
        egold_old_next = (i + 1) % EGOLD_OLD_STORE_CAP;
        if (egold_old_used < EGOLD_OLD_STORE_CAP) ++egold_old_used;
    }
    for (unsigned b = 0; b < width; ++b) {
        EGoldSramByte *byte = egold_sram_byte(xlat + b, true);
        if (!byte) continue;
        *byte = (EGoldSramByte){ .id = egold_sram_store_id, .serial = egold_tb_serial,
            .tb = egold_current_tb, .pc = pc, .value = (value >> (8 * b)) & 0xff };
    }
}

/* Observe the lifetime of the three confirmed PMIC result stores.
 * Private guest addresses are matched only inside this process; output
 * is slot, memory class, relative byte mask and actual instruction/TB.
 * Normal local-SRAM accesses are compared by canonical backing offset,
 * including ordinary mirrors. PEC and odd-word helper accesses excluded. */
static struct {
    hwaddr offset;
    uint32_t width, live, read;
} egold_pmic_watch[3];
static unsigned egold_pmic_watch_used, egold_pmic_watch_rx;
static bool egold_pmic_watch_live;

static bool egold_pmic_watch_local(CPUC166State *env, uint32_t addr,
                                    uint32_t width, bool write, hwaddr *offset)
{
    hwaddr len = width;
    C166CPU *cpu = env_archcpu(env);
    RCU_READ_LOCK_GUARD();
    MemoryRegion *mr = address_space_translate(&address_space_memory,
        addr & C166_ADDR_MASK, offset, &len, write, MEMTXATTRS_UNSPECIFIED);
    return mr && mr == cpu->local_memory && len >= width;
}

static uint32_t egold_pmic_watch_overlap(unsigned i, hwaddr offset, uint32_t width)
{
    uint32_t mask = 0;
    for (unsigned b = 0; b < width; ++b) {
        hwaddr off = (offset + b) - egold_pmic_watch[i].offset;
        if (off < egold_pmic_watch[i].width) mask |= 1u << off;
    }
    return mask & egold_pmic_watch[i].live;
}

void HELPER(egold_pmic_watch_read)(CPUC166State *env, uint32_t addr, uint32_t width)
{
    if (!egold_pmic_watch_live || width < 1 || width > 2) return;
    if (qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) > 600000000) {
        egold_pmic_watch_live = false;
        return;
    }
    hwaddr offset;
    if (!egold_pmic_watch_local(env, addr, width, false, &offset)) return;
    for (unsigned i = 0; i < egold_pmic_watch_used; ++i) {
        uint32_t mask = egold_pmic_watch_overlap(i, offset, width) & ~egold_pmic_watch[i].read;
        if (!mask) continue;
        egold_pmic_watch[i].read |= mask;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-lifetime ns=%" PRId64 " event=read slot=%u region=0 mask=%u tb=%x pc=0\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), i, mask, egold_current_tb);
    }
}

static void egold_pmic_watch_store(CPUC166State *env, uint32_t addr, uint32_t width, uint32_t pc)
{
    int64_t ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if (ns < 389900000 || ns > 600000000) return;
    bool candidate = pc == 0x9444c2 && egold_pmic_window(egold_current_tb) &&
        egold_pmic_watch_used < ARRAY_SIZE(egold_pmic_watch) &&
        egold_pmic_watch_used < egold_pmic_watch_rx;
    if (!egold_pmic_watch_live && !candidate) return;
    hwaddr offset;
    bool local = egold_pmic_watch_local(env, addr, width, true, &offset);
    if (egold_pmic_watch_live && local) {
        bool any = false;
        for (unsigned i = 0; i < egold_pmic_watch_used; ++i) {
            uint32_t mask = egold_pmic_watch_overlap(i, offset, width);
            if (mask) {
                egold_pmic_watch[i].live &= ~mask;
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-pmic-lifetime ns=%" PRId64 " event=overwrite slot=%u region=0 mask=%u tb=%x pc=%x\\n",
                    ns, i, mask, egold_current_tb, pc);
            }
            any |= egold_pmic_watch[i].live != 0;
        }
        egold_pmic_watch_live = any;
    }
    if (!candidate) return;
    unsigned i = egold_pmic_watch_used++;
    unsigned region = 0;
    {
        hwaddr xlat, len = width;
        C166CPU *cpu = env_archcpu(env);
        RCU_READ_LOCK_GUARD();
        MemoryRegion *mr = address_space_translate(&address_space_memory,
            addr & C166_ADDR_MASK, &xlat, &len, true, MEMTXATTRS_UNSPECIFIED);
        if (mr && len >= width) {
            if (mr == &cpu->iram_backing) region = 1;
            else if (mr == cpu->local_memory) region = 2;
            else if (mr == cpu->xbus_ram) region = 3;
            else if (memory_region_is_ram(mr)) region = 6;
            else region = 7;
        }
    }
    egold_pmic_watch[i].offset = local ? offset : 0;
    egold_pmic_watch[i].width = width;
    egold_pmic_watch[i].live = local ? (1u << width) - 1u : 0;
    egold_pmic_watch_live |= local;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-pmic-lifetime ns=%" PRId64 " event=store slot=%u region=%u mask=%u tb=%x pc=%x\\n",
        ns, i, region, (1u << width) - 1u, egold_current_tb, pc);
}

void HELPER(egold_mem_store)(CPUC166State *env, uint32_t addr, uint32_t width, uint32_t value, uint32_t pc)
{
    if (width != 1 && width != 2) return;
    egold_pmic_watch_store(env, addr, width, pc);
    egold_record_local_sram(env, addr, width, value, pc);
    memset(&egold_mem_stores[egold_mem_next], 0, sizeof(egold_mem_stores[egold_mem_next]));
    egold_mem_stores[egold_mem_next].address = addr & C166_ADDR_MASK;
    egold_mem_stores[egold_mem_next].width = width;
    egold_mem_stores[egold_mem_next].value = value;
    egold_mem_stores[egold_mem_next].tb = egold_current_tb;
    egold_mem_stores[egold_mem_next].serial = egold_tb_serial;
    if (egold_selected_source_tb(egold_current_tb) && egold_mem_insn_serial == egold_tb_serial) {
        egold_mem_stores[egold_mem_next].pc = egold_mem_insn_pc;
        egold_mem_stores[egold_mem_next].kind = egold_mem_insn_kind;
        egold_mem_stores[egold_mem_next].op = egold_mem_insn_op;
        if (egold_pending_source.serial == egold_tb_serial &&
            egold_pending_source.pc == egold_mem_insn_pc) {
            egold_mem_stores[egold_mem_next].src_kind = egold_pending_source.kind;
            egold_mem_stores[egold_mem_next].src_mask = egold_pending_source.mask;
            egold_mem_stores[egold_mem_next].src_equality = egold_pending_source.equality;
            egold_mem_stores[egold_mem_next].src_region = egold_pending_source.region;
            egold_mem_stores[egold_mem_next].src_public = egold_pending_source.public_addr;
            egold_mem_stores[egold_mem_next].src_pc = egold_pending_source.writer_pc;
            egold_mem_stores[egold_mem_next].src_tb = egold_pending_source.writer_tb;
            egold_mem_stores[egold_mem_next].src_serial = egold_pending_source.writer_serial;
            egold_mem_stores[egold_mem_next].source_hop = egold_pending_source.hop;
            egold_mem_stores[egold_mem_next].ancestry = egold_pending_source.ancestry;
        }
    }
    if (egold_pmic_window(egold_current_tb) && egold_mem_insn_serial == egold_tb_serial) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-store virtual_ns=%" PRId64 " serial=%" PRIu64 " pc=%x kind=%u src=%u public=%x writer_pc=%x writer_serial=%" PRIu64 "\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), egold_tb_serial, egold_mem_insn_pc,
            egold_mem_stores[egold_mem_next].kind, egold_mem_stores[egold_mem_next].src_kind,
            egold_mem_stores[egold_mem_next].src_public, egold_mem_stores[egold_mem_next].src_pc,
            egold_mem_stores[egold_mem_next].src_serial);
    }
    egold_mem_next = (egold_mem_next + 1) % EGOLD_MEM_RING_CAP;
    if (egold_mem_used < EGOLD_MEM_RING_CAP) ++egold_mem_used;
}

/* The selected writing TB was located by the 0.87 same-address match.
 * Associate only a completed ordinary store and its immediately preceding
 * operand observation, not a translation-time guess or data contents. */
void HELPER(egold_mem_insn_begin)(uint32_t pc, uint32_t kind, uint32_t op)
{
    if (!egold_selected_source_tb(egold_current_tb)) return;
    egold_mem_insn_pc = pc;
    egold_mem_insn_kind = kind;
    egold_mem_insn_op = op;
    egold_mem_insn_serial = egold_tb_serial;
    memset(&egold_pending_source, 0, sizeof(egold_pending_source));
    if (egold_pmic_window(egold_current_tb)) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-insn virtual_ns=%" PRId64 " serial=%" PRIu64 " pc=%x kind=%u op=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), egold_tb_serial, pc, kind, op);
    }
}

static void egold_source_start(uint32_t pc, unsigned kind)
{
    memset(&egold_pending_source, 0, sizeof(egold_pending_source));
    egold_pending_source.pc = pc;
    egold_pending_source.kind = kind;
    egold_pending_source.serial = egold_tb_serial;
}

static uint32_t egold_source_public_address(uint32_t addr)
{
    if (addr == 0xe806 || addr == 0xef3a || addr == 0xef3e ||
        addr == 0xf1b2 || addr == 0xffd8 || addr == 0xf1d4 ||
        addr == 0xff9a || addr == 0xf052 || addr == 0xfe6c ||
        addr == 0xf16c || addr == 0xec16) return addr;
    return 0;
}
void HELPER(egold_mem_source_sfr)(uint32_t pc, uint32_t addr)
{
    if (!egold_selected_source_tb(egold_current_tb)) return;
    egold_source_start(pc, 3);
    egold_pending_source.public_addr = egold_source_public_address(addr);
}

void HELPER(egold_mem_source_gpr)(void *bank, uint32_t off, uint32_t width, uint32_t pc)
{
    if (!egold_selected_source_tb(egold_current_tb) || !bank || width < 1 || width > 2 ||
        off + width > 32) return;
    egold_source_start(pc, 1);
    unsigned first = EGOLD_REG_RING_CAP;
    bool same = true;
    for (unsigned b = 0; b < width; ++b) {
        uintptr_t target = (uintptr_t)bank + off + b;
        for (unsigned n = 0; n < egold_reg_used; ++n) {
            unsigned i = (egold_reg_next + EGOLD_REG_RING_CAP - 1 - n) % EGOLD_REG_RING_CAP;
            if (target < egold_reg_stores[i].addr ||
                target - egold_reg_stores[i].addr >= egold_reg_stores[i].width) continue;
            egold_pending_source.mask |= 1u << b;
            if (first == EGOLD_REG_RING_CAP) first = i;
            else if (first != i) same = false;
            break;
        }
    }
    if (same && first != EGOLD_REG_RING_CAP &&
        egold_pending_source.mask == (1u << width) - 1) {
        egold_pending_source.writer_pc = egold_reg_stores[first].pc;
        egold_pending_source.writer_tb = egold_reg_stores[first].tb;
        egold_pending_source.writer_serial = egold_reg_stores[first].serial;
        egold_pending_source.hop = egold_reg_stores[first].hop;
        egold_pending_source.equality =
            memcmp((uint8_t *)bank + off, egold_reg_stores[first].value +
                ((uintptr_t)bank + off - egold_reg_stores[first].addr), width) == 0 ? 1 : 2;
        if (egold_selected_source_tb(egold_reg_stores[first].tb))
            egold_ancestry_prepend(&egold_pending_source.ancestry, &egold_reg_stores[first].hop,
                                   &egold_reg_stores[first].ancestry);
    }
}

void HELPER(egold_mem_source_address)(CPUC166State *env, uint32_t addr, uint32_t width, uint32_t pc, uint32_t value)
{
    if (!egold_selected_source_tb(egold_current_tb) || width < 1 || width > 2) return;
    egold_source_start(pc, 2);
    /* Classify the actual source region, no new guest memory access. */
    uint32_t physical = addr & C166_ADDR_MASK;
    hwaddr sram_offset = 0;
    {
        hwaddr xlat, len = width;
        C166CPU *cpu = env_archcpu(env);
        RCU_READ_LOCK_GUARD();
        MemoryRegion *mr = address_space_translate(&address_space_memory,
            physical, &xlat, &len, false, MEMTXATTRS_UNSPECIFIED);
        if (!mr || len < width) egold_pending_source.region = 0;
        else if (mr == &cpu->iram_backing) egold_pending_source.region = 1;
        else if (mr == cpu->local_memory) { egold_pending_source.region = 2; sram_offset = xlat; }
        else if (mr == cpu->xbus_ram) egold_pending_source.region = 3;
        else if (memory_region_is_rom(mr)) egold_pending_source.region = 4;
        else if (memory_region_is_romd(mr)) egold_pending_source.region = 5;
        else if (memory_region_is_ram(mr)) egold_pending_source.region = 6;
        else egold_pending_source.region = 7;
    }
    egold_pending_source.public_addr = egold_source_public_address(physical);
    /* Arm one result slot only after the actual native RXB operand at
     * this caller. The common store also executes before the PMIC reads,
     * so PC/time range alone is insufficient. */
    if (pc == 0x90a79e && physical == 0xec16 &&
        egold_pmic_window(egold_current_tb) &&
        egold_pmic_watch_rx < ARRAY_SIZE(egold_pmic_watch)) {
        ++egold_pmic_watch_rx;
    }

    unsigned first = EGOLD_MEM_RING_CAP;
    bool same = true;
    for (unsigned b = 0; b < width; ++b) {
        uint32_t target = (addr + b) & C166_ADDR_MASK;
        for (unsigned n = 0; n < egold_mem_used; ++n) {
            unsigned i = (egold_mem_next + EGOLD_MEM_RING_CAP - 1 - n) % EGOLD_MEM_RING_CAP;
            uint32_t offset = (target - egold_mem_stores[i].address) & C166_ADDR_MASK;
            if (offset >= egold_mem_stores[i].width) continue;
            egold_pending_source.mask |= 1u << b;
            if (first == EGOLD_MEM_RING_CAP) first = i;
            else if (first != i) same = false;
            break;
        }
    }
    if (same && first != EGOLD_MEM_RING_CAP &&
        egold_pending_source.mask == (1u << width) - 1) {
        egold_pending_source.writer_pc = egold_mem_stores[first].pc;
        egold_pending_source.writer_tb = egold_mem_stores[first].tb;
        egold_pending_source.writer_serial = egold_mem_stores[first].serial;
        if (egold_pending_source.region == 1 || egold_pending_source.region == 2 ||
            egold_pending_source.region == 3 || egold_pending_source.region == 6) {
            unsigned off = (addr - egold_mem_stores[first].address) & C166_ADDR_MASK;
            uint32_t mask = width == 1 ? 0xff : 0xffff;
            egold_pending_source.equality = ((egold_mem_stores[first].value >> (off * 8)) & mask) == (value & mask) ? 1 : 2;
        }
        if (egold_selected_source_tb(egold_mem_stores[first].tb) && egold_mem_stores[first].pc) {
            EGoldOriginHop head = {0};
            EGoldOriginHop *h = &head;
            h->kind = egold_mem_stores[first].kind;
            h->op = egold_mem_stores[first].op;
            h->source_kind = egold_mem_stores[first].src_kind;
            h->source_mask = egold_mem_stores[first].src_mask;
            h->equality = egold_mem_stores[first].src_equality;
            h->region = egold_mem_stores[first].src_region;
            h->public_addr = egold_mem_stores[first].src_public;
            h->writer_pc = egold_mem_stores[first].src_pc;
            h->writer_tb = egold_mem_stores[first].src_tb;
            h->writer_serial = egold_mem_stores[first].src_serial;
            egold_ancestry_prepend(&egold_pending_source.ancestry, h, &egold_mem_stores[first].ancestry);
        }
    } else if (pc == 0x92336e && egold_pending_source.region == 2) {
        /* The retained 16K store ring had no matching bytes for this load.
         * Query the whole-boot canonical SRAM table, not guest memory. */
        EGoldSramByte *first_byte = NULL;
        unsigned mask = 0;
        bool same_store = true, equal = true;
        for (unsigned b = 0; b < width; ++b) {
            EGoldSramByte *byte = egold_sram_byte(sram_offset + b, false);
            if (!byte || !byte->id) continue;
            mask |= 1u << b;
            if (!first_byte) first_byte = byte;
            else if (first_byte->id != byte->id) same_store = false;
            if (byte->value != ((value >> (8 * b)) & 0xff)) equal = false;
        }
        egold_pending_source.history = egold_sram_out_of_range ? 4 : mask ? 3 : 1;
        egold_pending_source.history_stores = egold_sram_store_id;
        egold_pending_source.mask = mask;
        if (first_byte && same_store && mask == (1u << width) - 1) {
            egold_pending_source.history = 2;
            egold_pending_source.writer_pc = first_byte->pc;
            egold_pending_source.writer_tb = first_byte->tb;
            egold_pending_source.writer_serial = first_byte->serial;
            egold_pending_source.equality = equal ? 1 : 2;
            if (first_byte->pc == 0x92304e && first_byte->tb == 0x923008) {
                for (unsigned n = 0; n < egold_old_used; ++n) {
                    unsigned i = (egold_old_next + EGOLD_OLD_STORE_CAP - 1 - n) % EGOLD_OLD_STORE_CAP;
                    if (egold_old_stores[i].id == first_byte->id) {
                        egold_ancestry_prepend(&egold_pending_source.ancestry,
                            &egold_old_stores[i].hop, &egold_old_stores[i].ancestry);
                        break;
                    }
                }
            }
        }
    }
}

static unsigned egold_gpr_phase, egold_gpr_writes;
static uint64_t egold_gpr_start_serial;
static bool egold_gpr_truncated;

static void egold_gpr_window(uint32_t pc)
{
    if (pc == 0xdc9152) {
        memset(egold_gpr_bytes, 0, sizeof(egold_gpr_bytes));
        memset(egold_cmp_probe, 0, sizeof(egold_cmp_probe));
        memset(&egold_first_input_probe, 0, sizeof(egold_first_input_probe));
        memset(&egold_input_origin, 0, sizeof(egold_input_origin));
        egold_gpr_phase = 1;
        egold_gpr_writes = 0;
        egold_gpr_truncated = false;
        egold_gpr_start_serial = egold_tb_serial;
    } else if (egold_gpr_phase == 1 && pc == 0xdc915e) {
        egold_gpr_phase = 2;
    } else if (egold_gpr_phase == 2 && pc == 0xdc9166) {
        egold_gpr_phase = 3;
    } else if (egold_gpr_phase == 3 && pc == 0xdc91c0) {
        egold_gpr_phase = 4;
    } else if (egold_gpr_phase == 4 && pc == 0xa4) {
        egold_gpr_phase = 5;
    } else if (egold_gpr_phase == 5 && pc == 0x91f55a) {
        egold_gpr_phase = 6;
    } else if (egold_gpr_phase == 6 && pc == 0xdc91c4) {
        egold_gpr_phase = 7;
    }
}

static unsigned egold_gpr_find(uintptr_t addr)
{
    unsigned first = (unsigned)((addr ^ (addr >> 10)) % EGOLD_GPR_CAP);
    for (unsigned n = 0; n < EGOLD_GPR_CAP; ++n) {
        unsigned i = (first + n) % EGOLD_GPR_CAP;
        if (!egold_gpr_bytes[i].write_id || egold_gpr_bytes[i].addr == addr)
            return i;
    }
    return EGOLD_GPR_CAP;
}

void HELPER(egold_gpr_write)(void *bank, uint32_t off, uint32_t width, uint32_t pc)
{
    if (!bank || (width != 1 && width != 2) || off + width > 32) return;
    memset(&egold_reg_stores[egold_reg_next], 0, sizeof(egold_reg_stores[egold_reg_next]));
    egold_reg_stores[egold_reg_next].addr = (uintptr_t)bank + off;
    egold_reg_stores[egold_reg_next].width = width;
    memcpy(egold_reg_stores[egold_reg_next].value, (uint8_t *)bank + off, width);
    egold_reg_stores[egold_reg_next].pc = pc;
    egold_reg_stores[egold_reg_next].tb = egold_current_tb;
    egold_reg_stores[egold_reg_next].serial = egold_tb_serial;
    if (pc == 0x86b2be && egold_current_tb == 0x86b2be)
        egold_save_early_path();
    if (egold_selected_source_tb(egold_current_tb) &&
        egold_mem_insn_pc == pc && egold_mem_insn_serial == egold_tb_serial) {
        EGoldOriginHop *hop = &egold_reg_stores[egold_reg_next].hop;
        hop->kind = egold_mem_insn_kind;
        hop->op = egold_mem_insn_op;
        if ((egold_single_data_gpr_kind(hop->kind) ||
             (hop->kind == 27 && egold_pending_source.kind == 2)) &&
            egold_pending_source.serial == egold_tb_serial &&
            egold_pending_source.pc == pc) {
            hop->source_kind = egold_pending_source.kind;
            hop->source_mask = egold_pending_source.mask;
            hop->equality = egold_pending_source.equality;
            hop->history = egold_pending_source.history;
            hop->history_stores = egold_pending_source.history_stores;
            hop->region = egold_pending_source.region;
            hop->public_addr = egold_pending_source.public_addr;
            hop->writer_pc = egold_pending_source.writer_pc;
            hop->writer_tb = egold_pending_source.writer_tb;
            hop->writer_serial = egold_pending_source.writer_serial;
            egold_reg_stores[egold_reg_next].ancestry = egold_pending_source.ancestry;
        }
    }

    if (egold_pmic_window(egold_current_tb) && egold_mem_insn_serial == egold_tb_serial &&
        egold_mem_insn_pc == pc) {
        const EGoldOriginHop *hop = &egold_reg_stores[egold_reg_next].hop;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-gpr virtual_ns=%" PRId64 " serial=%" PRIu64 " pc=%x kind=%u src=%u public=%x writer_pc=%x writer_serial=%" PRIu64 "\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), egold_tb_serial, pc,
            hop->kind, hop->source_kind, hop->public_addr, hop->writer_pc, hop->writer_serial);
    }
    egold_reg_next = (egold_reg_next + 1) % EGOLD_REG_RING_CAP;
    if (egold_reg_used < EGOLD_REG_RING_CAP) ++egold_reg_used;
    if (!egold_gpr_phase || egold_gpr_truncated) return;
    if (egold_gpr_writes >= 4096) {
        egold_gpr_truncated = true;
        return;
    }
    ++egold_gpr_writes;
    for (unsigned b = 0; b < width; ++b) {
        uintptr_t addr = (uintptr_t)bank + off + b;
        unsigned i = egold_gpr_find(addr);
        if (i == EGOLD_GPR_CAP) {
            egold_gpr_truncated = true;
            return;
        }
        egold_gpr_bytes[i].addr = addr;
        egold_gpr_bytes[i].write_id = egold_gpr_writes;
        egold_gpr_bytes[i].pc = pc;
        egold_gpr_bytes[i].phase = egold_gpr_phase;
    }
}

void HELPER(egold_gpr_compare)(void *bank, uint32_t off, uint32_t width, uint32_t pc)
{
    if (!egold_gpr_phase || !bank || (width != 1 && width != 2) ||
        off + width > 32) return;
    unsigned k = pc == 0xdc9168 ? 0 : pc == 0xdc91d4 ? 1 : pc == 0xdc9166 ? 2 : 3;
    egold_cmp_probe[k].valid = true;
    egold_cmp_probe[k].pc = pc;
    egold_cmp_probe[k].serial = egold_tb_serial;
    egold_cmp_probe[k].phase = egold_gpr_phase;
    egold_cmp_probe[k].width = width;
    egold_cmp_probe[k].mask = 0;
    egold_cmp_probe[k].writer_phase = 0;
    egold_cmp_probe[k].writer_pc = 0;
    uint64_t first_id = 0;
    bool same = true;
    unsigned first_phase = 0;
    uint32_t first_pc = 0;
    for (unsigned b = 0; b < width; ++b) {
        uintptr_t addr = (uintptr_t)bank + off + b;
        unsigned i = egold_gpr_find(addr);
        if (i == EGOLD_GPR_CAP || !egold_gpr_bytes[i].write_id) continue;
        egold_cmp_probe[k].mask |= 1u << b;
        if (!first_id) {
            first_id = egold_gpr_bytes[i].write_id;
            first_pc = egold_gpr_bytes[i].pc;
            first_phase = egold_gpr_bytes[i].phase;
        } else if (first_id != egold_gpr_bytes[i].write_id) {
            same = false;
        }
    }
    if (!egold_gpr_truncated && same &&
        egold_cmp_probe[k].mask == (1u << width) - 1) {
        egold_cmp_probe[k].writer_pc = first_pc;
        egold_cmp_probe[k].writer_phase = first_phase;
    }
}

/* Classify only the actual first-call input load, after return from its
 * original memory access. Never record arbitrary address or contents. */
void HELPER(egold_first_input)(CPUC166State *env, uint32_t address,
                              uint32_t width, uint32_t pc)
{
    if (egold_gpr_phase != 2 || pc != 0xdc915e) return;
    uint32_t physical = address & C166_ADDR_MASK;
    unsigned region = 5;
    uint32_t public_addr = 0;
    if ((physical >= C166_IRAM_BASE && physical < C166_IRAM_END) ||
        (env->model->mirrors_iram && physical >= C166_IRAM_MIRROR_BASE &&
         physical < C166_IRAM_MIRROR_BASE + C166_IRAM_MIRROR_SIZE)) {
        region = 1;
    } else if (physical >= 0xe800 && physical < 0xec00 &&
               c166_cpu_is_xbus_ram(env_archcpu(env), physical)) {
        region = 2;
    } else if (physical == 0xe806 || physical == 0xef3a ||
               physical == 0xef3e || physical == 0xf1b2 ||
               physical == 0xffd8 || physical == 0xf1d4 ||
               physical == 0xff9a || physical == 0xf052 ||
               physical == 0xfe6c || physical == 0xf16c) {
        region = 3;
        public_addr = physical;
    } else if ((physical >= 0xf000 && physical < 0xf200) ||
               (physical >= 0xfe00 && physical <= 0xffff)) {
        region = 4;
    }
    egold_first_input_probe.valid = true;
    egold_first_input_probe.serial = egold_tb_serial;
    egold_first_input_probe.pc = pc;
    egold_first_input_probe.width = width;
    egold_first_input_probe.region = region;
    egold_first_input_probe.public_addr = public_addr;
    egold_input_origin.valid = true;
    egold_input_origin.retained = egold_mem_used;
    {
        hwaddr xlat, len = width;
        C166CPU *cpu = env_archcpu(env);
        RCU_READ_LOCK_GUARD();
        MemoryRegion *mr = address_space_translate(&address_space_memory,
            physical, &xlat, &len, false, MEMTXATTRS_UNSPECIFIED);
        if (!mr || len < width) egold_input_origin.mapping = 0;
        else if (mr == &cpu->iram_backing) egold_input_origin.mapping = 1;
        else if (mr == cpu->local_memory) egold_input_origin.mapping = 2;
        else if (mr == cpu->xbus_ram) egold_input_origin.mapping = 3;
        else if (memory_region_is_rom(mr)) egold_input_origin.mapping = 4;
        else if (memory_region_is_romd(mr)) egold_input_origin.mapping = 5;
        else if (memory_region_is_ram(mr)) egold_input_origin.mapping = 6;
        else egold_input_origin.mapping = 7;
    }
    unsigned first = EGOLD_MEM_RING_CAP;
    bool same = true;
    for (unsigned b = 0; b < width; ++b) {
        uint32_t target = (physical + b) & C166_ADDR_MASK;
        for (unsigned n = 0; n < egold_mem_used; ++n) {
            unsigned i = (egold_mem_next + EGOLD_MEM_RING_CAP - 1 - n) % EGOLD_MEM_RING_CAP;
            uint32_t offset = (target - egold_mem_stores[i].address) & C166_ADDR_MASK;
            if (offset >= egold_mem_stores[i].width) continue;
            egold_input_origin.found_mask |= 1u << b;
            if (first == EGOLD_MEM_RING_CAP) first = i;
            else if (i != first) same = false;
            break;
        }
    }
    if (same && first != EGOLD_MEM_RING_CAP &&
        egold_input_origin.found_mask == (1u << width) - 1) {
        egold_input_origin.same_writer = 1;
        egold_input_origin.writer_tb = egold_mem_stores[first].tb;
        egold_input_origin.writer_serial = egold_mem_stores[first].serial;
        egold_input_origin.writer_pc = egold_mem_stores[first].pc;
        egold_input_origin.writer_kind = egold_mem_stores[first].kind;
        egold_input_origin.src_kind = egold_mem_stores[first].src_kind;
        egold_input_origin.src_mask = egold_mem_stores[first].src_mask;
        egold_input_origin.src_pc = egold_mem_stores[first].src_pc;
        egold_input_origin.src_tb = egold_mem_stores[first].src_tb;
        egold_input_origin.src_serial = egold_mem_stores[first].src_serial;
        egold_input_origin.source_hop = egold_mem_stores[first].source_hop;
    }

}

static void egold_vector_record(uint32_t pc)
{
    if (pc == 0xa4) {
        unsigned i = egold_vector_next;
        egold_vector[i].start_serial = egold_tb_serial;
        egold_vector[i].ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        egold_vector[i].used = 0;
        egold_vector[i].edge_used = 0;
        egold_vector[i].capped = false;
        egold_vector_next = (i + 1) % EGOLD_VECTOR_CAP;
        if (egold_vector_used < EGOLD_VECTOR_CAP) ++egold_vector_used;
        ++egold_vector_total;
    }
    if (!egold_vector_used) return;
    unsigned i = (egold_vector_next + EGOLD_VECTOR_CAP - 1) % EGOLD_VECTOR_CAP;
    if (egold_vector[i].capped) return;
    unsigned n = egold_vector[i].used;
    if (n && egold_vector[i].entries[n-1].pc == pc) {
        if (egold_vector[i].entries[n-1].repeat < UINT_MAX) {
            ++egold_vector[i].entries[n-1].repeat;
        }
    } else if (n == EGOLD_VECTOR_TB_CAP) {
        egold_vector[i].capped = true;
    } else {
        egold_vector[i].entries[n].pc = pc;
        egold_vector[i].entries[n].repeat = 1;
        ++egold_vector[i].used;
    }
}

void HELPER(egold_path_record)(uint32_t pc)
{
    ++egold_tb_serial;
    /* C55 actual D0950 RXB time from repeated 0.113/0.114 runs. A
     * bounded private TB-only window; no branch values or firmware bytes.
     * The parser links each actual RXB read, not the assumed time. */
    static unsigned pmic_path_count;
    int64_t pmic_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if (pmic_ns >= 389900000 && pmic_ns <= 390700000 && pmic_path_count < 16384) {
        ++pmic_path_count;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-pmic-path virtual_ns=%" PRId64 " serial=%" PRIu64 " tb=%x\\n",
            pmic_ns, egold_tb_serial, pc);
    }
    egold_current_tb = pc;
    egold_gpr_window(pc);
    egold_vector_record(pc);
    egold_last_z_pc = egold_last_c_pc = 0;
    egold_cmp_pc = egold_cmp_left = egold_cmp_right = 0;
    unsigned last = (egold_path_next + EGOLD_PATH_CAP - 1) % EGOLD_PATH_CAP;
    if (egold_path_used && egold_path[last].pc == pc) {
        egold_path[last].serial = egold_tb_serial;
        if (egold_path[last].repeat < UINT_MAX) {
            ++egold_path[last].repeat;
        }
        return;
    }
    egold_path[egold_path_next].pc = pc;
    egold_path[egold_path_next].repeat = 1;
    egold_path[egold_path_next].serial = egold_tb_serial;
    egold_path_next = (egold_path_next + 1) % EGOLD_PATH_CAP;
    if (egold_path_used < EGOLD_PATH_CAP) {
        ++egold_path_used;
    }
}

/* Record the actual flag-writer site, never the flag or operand value. */
void HELPER(egold_runtime_flags)(CPUC166State *env, uint32_t pc, uint32_t mask)
{
    (void)env;
    if (mask & 1) egold_last_z_pc = pc;
    if (mask & 2) egold_last_c_pc = pc;
}

/* Categorize the already accessed address; never record the address or value. */
void HELPER(egold_compare_source)(CPUC166State *env, uint32_t pc,
                                 uint32_t left, uint32_t indirect,
                                 uint32_t address)
{
    uint32_t right = 1; /* immediate */
    if (indirect) {
        uint32_t physical = address & C166_ADDR_MASK;
        if ((physical >= C166_IRAM_BASE && physical < C166_IRAM_END) ||
            (env->model->mirrors_iram && physical >= C166_IRAM_MIRROR_BASE &&
             physical < C166_IRAM_MIRROR_BASE + C166_IRAM_MIRROR_SIZE)) {
            right = 2;
        } else if (physical >= 0xe800 && physical < 0xec00 &&
                   c166_cpu_is_xbus_ram(env_archcpu(env), physical)) {
            right = 3;
        } else if (physical == 0xe806 || physical == 0xef3a ||
                   physical == 0xef3e || physical == 0xf1b2 ||
                   physical == 0xffd8 || physical == 0xf1d4 ||
                   physical == 0xff9a || physical == 0xf052 ||
                   physical == 0xfe6c || physical == 0xf16c) {
            right = 4;
        } else {
            right = 5;
        }
    }
    egold_cmp_pc = pc;
    egold_cmp_left = left;
    egold_cmp_right = right;
}

/* Record only executed exit metadata for selected translated TBs. */
void HELPER(egold_runtime_edge)(CPUC166State *env, uint32_t tb, uint32_t pc,
                               uint32_t slot, uint32_t target)
{
    (void)env;
    if (target > C166_ADDR_MASK || slot > 5) return;
    if (egold_vector_used && (tb == 0x91ef82 || tb == 0x977b2e || tb == 0x91f55a)) {
        unsigned i = (egold_vector_next + EGOLD_VECTOR_CAP - 1) % EGOLD_VECTOR_CAP;
        unsigned j = egold_vector[i].edge_used;
        if (!egold_vector[i].capped && j < ARRAY_SIZE(egold_vector[i].edges)) {
            egold_vector[i].edges[j].serial = egold_tb_serial;
            egold_vector[i].edges[j].tb = tb;
            egold_vector[i].edges[j].pc = pc;
            egold_vector[i].edges[j].slot = slot;
            egold_vector[i].edges[j].target = target;
            egold_vector[i].edges[j].z_pc = egold_last_z_pc;
            egold_vector[i].edges[j].c_pc = egold_last_c_pc;
            ++egold_vector[i].edge_used;
        }
    }
    egold_edges[egold_edges_next].serial = egold_tb_serial;
    egold_edges[egold_edges_next].tb = tb;
    egold_edges[egold_edges_next].pc = pc;
    egold_edges[egold_edges_next].slot = slot;
    egold_edges[egold_edges_next].target = target;
    egold_edges[egold_edges_next].z_pc = egold_last_z_pc;
    egold_edges[egold_edges_next].c_pc = egold_last_c_pc;
    egold_edges[egold_edges_next].cmp_pc = egold_cmp_pc;
    egold_edges[egold_edges_next].cmp_left = egold_cmp_left;
    egold_edges[egold_edges_next].cmp_right = egold_cmp_right;
    egold_edges_next = (egold_edges_next + 1) % EGOLD_PATH_CAP;
    if (egold_edges_used < EGOLD_PATH_CAP) ++egold_edges_used;
}

void HELPER(egold_path_snapshot)(CPUC166State *env, uint32_t pc)
{
    (void)env;
    static unsigned snapshots;
    if (snapshots >= 8) {
        return;
    }
    ++snapshots;
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-gpr-window snapshot=%u start_serial=%" PRIu64 " phase=%u writes=%u truncated=%u\\n",
        snapshots, egold_gpr_start_serial, egold_gpr_phase, egold_gpr_writes,
        (unsigned)egold_gpr_truncated);
    for (unsigned k = 0; k < ARRAY_SIZE(egold_cmp_probe); ++k) {
        if (egold_cmp_probe[k].valid) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-gpr-source snapshot=%u pc=%x serial=%" PRIu64
                " phase=%u width=%u mask=%u writer_pc=%x writer_phase=%u\\n",
                snapshots, egold_cmp_probe[k].pc, egold_cmp_probe[k].serial,
                egold_cmp_probe[k].phase, egold_cmp_probe[k].width,
                egold_cmp_probe[k].mask, egold_cmp_probe[k].writer_pc,
                egold_cmp_probe[k].writer_phase);
        }
    }
    if (egold_first_input_probe.valid) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-first-input snapshot=%u pc=%x serial=%" PRIu64
            " width=%u region=%u public_addr=%x\\n",
            snapshots, egold_first_input_probe.pc, egold_first_input_probe.serial,
            egold_first_input_probe.width, egold_first_input_probe.region,
            egold_first_input_probe.public_addr);
    }
    if (egold_input_origin.valid) {
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-input-origin snapshot=%u mapping=%u retained=%u mask=%u same=%u"
            " writer_tb=%x writer_serial=%" PRIu64 " writer_pc=%x kind=%u src_kind=%u src_mask=%u src_pc=%x src_tb=%x src_serial=%" PRIu64 " hop_kind=%u hop_op=%u hop_src=%u hop_mask=%u hop_region=%u hop_public=%x hop_pc=%x hop_tb=%x hop_serial=%" PRIu64 "\\n",
            snapshots, egold_input_origin.mapping, egold_input_origin.retained,
            egold_input_origin.found_mask, egold_input_origin.same_writer,
            egold_input_origin.writer_tb, egold_input_origin.writer_serial,
            egold_input_origin.writer_pc, egold_input_origin.writer_kind,
            egold_input_origin.src_kind, egold_input_origin.src_mask, egold_input_origin.src_pc,
            egold_input_origin.src_tb, egold_input_origin.src_serial,
            egold_input_origin.source_hop.kind, egold_input_origin.source_hop.op,
            egold_input_origin.source_hop.source_kind, egold_input_origin.source_hop.source_mask,
            egold_input_origin.source_hop.region, egold_input_origin.source_hop.public_addr,
            egold_input_origin.source_hop.writer_pc, egold_input_origin.source_hop.writer_tb,
            egold_input_origin.source_hop.writer_serial);
        /* Walk the retained same-TB GPR provenance, never the operand values.
         * Stop at an ambiguous store, a different TB, or an unclassified source. */
        uint32_t next_pc = egold_input_origin.src_pc;
        uint64_t next_serial = egold_input_origin.src_serial;
        for (unsigned depth = 0; depth < 16 && next_pc &&
             next_serial == egold_input_origin.writer_serial; ++depth) {
            unsigned found = EGOLD_REG_RING_CAP, matches = 0;
            for (unsigned n = 0; n < egold_reg_used; ++n) {
                unsigned i = (egold_reg_next + EGOLD_REG_RING_CAP - 1 - n) % EGOLD_REG_RING_CAP;
                if (egold_reg_stores[i].pc == next_pc &&
                    egold_reg_stores[i].tb == 0x9219b2 &&
                    egold_reg_stores[i].serial == next_serial) {
                    found = i;
                    ++matches;
                }
            }
            if (matches != 1 || !egold_reg_stores[found].hop.kind) break;
            const EGoldOriginHop *h = &egold_reg_stores[found].hop;
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-origin-chain snapshot=%u depth=%u pc=%x serial=%" PRIu64
                " kind=%u op=%u src=%u mask=%u region=%u public=%x writer_pc=%x writer_tb=%x writer_serial=%" PRIu64 " equal=%u history=%u history_stores=%" PRIu64 "\\n",
                snapshots, depth, next_pc, next_serial, h->kind, h->op,
                h->source_kind, h->source_mask, h->region, h->public_addr,
                h->writer_pc, h->writer_tb, h->writer_serial, h->equality, h->history, h->history_stores);
            const EGoldAncestry *anc = &egold_reg_stores[found].ancestry;
            /* Emit only the exact primary ancestry actually carried by
             * the memory read, including later register/memory transitions. */
            const EGoldOriginHop *link = h;
            if (h->source_kind == 2) for (unsigned n = 0; n < anc->used; ++n) {
                const EGoldOriginHop *m = &anc->rows[n];
                if ((link->source_kind != 1 && link->source_kind != 2) ||
                    !link->source_mask || !link->writer_pc ||
                    !egold_selected_source_tb(link->writer_tb) || !m->kind) break;
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-origin-memory-parent snapshot=%u depth=%u pc=%x serial=%" PRIu64
                    " kind=%u op=%u src=%u mask=%u region=%u public=%x writer_pc=%x writer_tb=%x writer_serial=%" PRIu64 " equal=%u history=%u history_stores=%" PRIu64 "\\n",
                    snapshots, depth, link->writer_pc, link->writer_serial,
                    m->kind, m->op, m->source_kind, m->source_mask, m->region, m->public_addr,
                    m->writer_pc, m->writer_tb, m->writer_serial, m->equality, m->history, m->history_stores);
                if (link->writer_pc == 0x86b2be && link->writer_tb == 0x86b2be)
                    egold_emit_early_path(snapshots, link->writer_serial);
                link = m;
            }
            if (h->source_kind != 1 || !h->source_mask || h->writer_tb != 0x9219b2 ||
                h->writer_pc >= next_pc || h->writer_serial != next_serial) break;
            next_pc = h->writer_pc;
        }
    }
    egold_gpr_phase = 0;
    unsigned used = MIN(egold_path_used, 64u);
    unsigned edge_used = MIN(egold_edges_used, 64u);
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-b102-path ns=%" PRId64 " snapshot=%u expected_pc=%x entries=%u edges=%u\\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), snapshots, pc, used, edge_used);
    for (unsigned i = 0; i < used; ++i) {
        unsigned j = (egold_path_next + EGOLD_PATH_CAP - used + i) % EGOLD_PATH_CAP;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-b102-path-entry snapshot=%u index=%u pc=%x repeat=%u serial=%" PRIu64 "\\n",
            snapshots, i, egold_path[j].pc, egold_path[j].repeat,
            egold_path[j].serial);
    }
    for (unsigned i = 0; i < edge_used; ++i) {
        unsigned j = (egold_edges_next + EGOLD_PATH_CAP - edge_used + i) % EGOLD_PATH_CAP;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-b102-runtime-edge snapshot=%u index=%u serial=%" PRIu64 " tb=%x pc=%x slot=%u target=%x zpc=%x cpc=%x cmp_pc=%x cmp_left=%u cmp_right=%u\\n",
            snapshots, i, egold_edges[j].serial, egold_edges[j].tb,
            egold_edges[j].pc, egold_edges[j].slot, egold_edges[j].target,
            egold_edges[j].z_pc, egold_edges[j].c_pc,
            egold_edges[j].cmp_pc, egold_edges[j].cmp_left, egold_edges[j].cmp_right);
    }
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-vector-summary snapshot=%u total=%" PRIu64 " retained=%u\\n",
        snapshots, egold_vector_total, egold_vector_used);
    for (unsigned i = 0; i < egold_vector_used; ++i) {
        unsigned j = (egold_vector_next + EGOLD_VECTOR_CAP - egold_vector_used + i) % EGOLD_VECTOR_CAP;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-vector-window snapshot=%u index=%u ns=%" PRId64
            " serial=%" PRIu64 " entries=%u capped=%u edges=%u\\n",
            snapshots, i, egold_vector[j].ns,
            egold_vector[j].start_serial, egold_vector[j].used,
            (unsigned)egold_vector[j].capped, egold_vector[j].edge_used);
        for (unsigned k = 0; k < egold_vector[j].used; ++k) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-vector-entry snapshot=%u window=%u index=%u pc=%x repeat=%u\\n",
                snapshots, i, k, egold_vector[j].entries[k].pc,
                egold_vector[j].entries[k].repeat);
        }
        for (unsigned k = 0; k < egold_vector[j].edge_used; ++k) {
            qemu_log_mask(LOG_GUEST_ERROR,
                "egold-vector-edge snapshot=%u window=%u index=%u serial=%" PRIu64
                " tb=%x pc=%x slot=%u target=%x zpc=%x cpc=%x\\n",
                snapshots, i, k, egold_vector[j].edges[k].serial,
                egold_vector[j].edges[k].tb, egold_vector[j].edges[k].pc,
                egold_vector[j].edges[k].slot, egold_vector[j].edges[k].target,
                egold_vector[j].edges[k].z_pc, egold_vector[j].edges[k].c_pc);
        }
    }
}
"""+a)
    p.write_text(s)
    p=root/"target/c166/translate.c";s=p.read_text()
    a="static void c166_tr_tb_start(DisasContextBase *base, CPUState *_cs) {"
    s=once(s,a,a+"""
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_path_record(tcg_constant_i32(base->pc_first));
    }
""")
    # 0.74 instrumentation failed at the pre-instruction snapshot.
    # Keep the bounded TB ring. Emit only after the real diagnostic-register
    # word store returns, using the same environment ABI as the XRAM helper.
    a="    observe_xram_access(addr, is_byte, true);"
    s=once(s,a,a+"""
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_mem_store(tcg_env, addr, tcg_constant_i32(is_byte ? 1 : 2), value, tcg_constant_i32(ctx->pc));
    }
    if (!is_byte && g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        TCGLabel *skip_snapshot = gen_new_label();
        TCGv_i32 physical = tcg_temp_new_i32();
        TCGv_i32 word = tcg_temp_new_i32();
        tcg_gen_andi_i32(physical, addr, C166_ADDR_MASK);
        tcg_gen_brcondi_i32(TCG_COND_NE, physical, 0xfe8e, skip_snapshot);
        tcg_gen_andi_i32(word, value, 0xffff);
        tcg_gen_brcondi_i32(TCG_COND_NE, word, 0xb102, skip_snapshot);
        gen_helper_egold_path_snapshot(tcg_env, tcg_constant_i32(0xdc9e6c));
        gen_set_label(skip_snapshot);
    }
""")

    # store_data is a translator helper, not a decoder: thread the actual
    # DisasContext from every pinned caller, including stack and MAC helpers.
    # This supplies the instruction PC without adding guest-visible state.
    for old,new in (
        ("static void store_data(TCGv_i32 addr,", "static void store_data(DisasContext *ctx, TCGv_i32 addr,"),
        ("store_data(addr, value, is_byte);", "store_data(ctx, addr, value, is_byte);"),
        ("store_data(tcg_constant_i32(addr), value, false);", "store_data(ctx, tcg_constant_i32(addr), value, false);"),
        ("store_data(tcg_constant_i32(addr), value, true);", "store_data(ctx, tcg_constant_i32(addr), value, true);"),
        ("static void push(TCGv_i32 value)", "static void push(DisasContext *ctx, TCGv_i32 value)"),
        ("store_data(stack_address(sp), value, false);", "store_data(ctx, stack_address(sp), value, false);"),
        ("push(ip);", "push(ctx, ip);"),
        ("push(load_short(ctx, operand));", "push(ctx, load_short(ctx, operand));"),
        ("push(segment);", "push(ctx, segment);"),
        ("static void move_mac_data(TCGv_i32 idx,", "static void move_mac_data(DisasContext *ctx, TCGv_i32 idx,"),
        ("store_data(make_idx_address(target), value, false);", "store_data(ctx, make_idx_address(target), value, false);"),
        ("move_mac_data(idx, idx_mode, op1);", "move_mac_data(ctx, idx, idx_mode, op1);"),
        ("store_data(make_idx_address(idx), value, false);", "store_data(ctx, make_idx_address(idx), value, false);"),
        ("store_data(extend_pointer(ctx, pointer), load_mac_store_value(a), false);", "store_data(ctx, extend_pointer(ctx, pointer), load_mac_store_value(a), false);"),
    ):
        s=once(s,old,new)
    if s.count("push(value);") != 2:
        raise RuntimeError("unexpected push call count")
    s=s.replace("push(value);","push(ctx, value);")
    p.write_text(s)

    # Timestamp only AMD's public autoselect selector, not returned words,
    # raw physical addresses, sector protection values or SecSi contents.
    p=root/"hw/block/cfi-flash/amd.c";s=p.read_text()
    a='#include "qemu/timer.h"'
    s=once(s,a,a+""" 
#include "system/tcg.h"
#include "hw/core/cpu.h"
#ifdef CONFIG_TCG
#include "accel/tcg/cpu-loop.h"
#endif
""")
    a="""static uint16_t cfi_amd_read_autoselect(CFIAmdPart *ap, uint32_t offset) {
    CFIFlashPart *p = &ap->parent;
    CFIFlashState *flash = p->flash;
    uint16_t index = (offset >> 1) & CFI_INDEX_MASK;"""
    s=once(s,a,a+"""
    if (index <= 0x0f) {
        uint64_t pc = 0, lr = 0;
        bool has_pc = false;
#ifdef CONFIG_TCG
        if (tcg_enabled() && current_cpu) {
            has_pc = cpu_get_io_context(current_cpu, &pc, &lr);
        }
#endif
        DEBUG_LOG(&flash->dbg,
                  "egold-amd-autoselect virtual_ns=%" PRId64 " index=%02x pc_valid=%u pc=%" PRIx64 "\\n",
                  qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)index,
                  (unsigned)has_pc, has_pc ? pc : 0);
    }
""")
    p.write_text(s)

    # Replace upstream verbose Intel OTP read logging with category/time only
    # for this experiment. Device data and returned value remain unchanged.
    p=root/"hw/block/cfi-flash/intel.c";s=p.read_text()
    for i in (0,1):
        a=f'DEBUG_LOG(&flash->dbg, "<%d> OTP{i} %02X: %04X\\n", p->n, index - flash->otp{i}.addr, value);'
        b=f'DEBUG_LOG(&flash->dbg, "egold-protection-region-read region={i} virtual_ns=%" PRId64 "\\n", qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));'
        if i == 0:
            # Public Intel J3A partition metadata only. Do not emit address,
            # returned word, serial or user data. Configuration is distinct
            # from verification of authentic matching hardware contents.
            b = """{
            uint32_t region_offset = (index - flash->otp0.addr) * sizeof(uint16_t);
            const char *kind = region_offset < flash->otp0.lock_size ? "lock" :
                region_offset < flash->otp0.lock_size + flash->otp0.factory_size ? "factory" : "user";
            bool provisioning_configured = (flash->otp0_file && *flash->otp0_file) ||
                (flash->hex_otp0_data && *flash->hex_otp0_data);
            DEBUG_LOG(&flash->dbg,
                "egold-protection-region-read region=0 virtual_ns=%" PRId64 " category=%s configured=%u\\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), kind, (unsigned)provisioning_configured);
        }"""
        s=once(s,a,b)
    # Timestamp ordinary array programming only, accepted transfer is
    # distinct from completion of the model's program operation.
    a=r'DEBUG_LOG(&p->flash->dbg, "<%d> cmd buffered program (%02"PRIX64")\n", p->n, value);'
    s=once(s,a,a+r'''
                DEBUG_LOG(&p->flash->dbg,
                    "egold-nor-program ns=%" PRId64 " event=setup failed=0\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));''')
    a=r'DEBUG_LOG(&p->flash->dbg, "<%d> confirm buffered program\n", p->n);'
    s=once(s,a,a+r'''
    DEBUG_LOG(&p->flash->dbg,
        "egold-nor-program ns=%" PRId64 " event=submit failed=%u\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)(error != 0));''')
    a="    ip->status |= CFI_INTEL_STATUS_READY | ip->end_status;"
    s=once(s,a,a+r'''
    if (op == &p->program) {
        DEBUG_LOG(&p->flash->dbg,
            "egold-nor-program ns=%" PRId64 " event=complete failed=%u\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), (unsigned)is_failed);
    }''')
    p.write_text(s)

if __name__=="__main__":
    apply(Path(sys.argv[1]))
