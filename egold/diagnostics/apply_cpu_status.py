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
p.write_text(s)
