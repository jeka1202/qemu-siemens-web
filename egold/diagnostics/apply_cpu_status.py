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
    }
''')
p.write_text(s)
