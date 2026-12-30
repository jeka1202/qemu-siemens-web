"""C55 display observation. Only the public aggregate may leave the runner.

QEMU 09e814446e3298949f6344800fcb4058496d7aed:
  accel/tcg/{cpu-exec,cpu-exec-common}.c, include/exec/translation-block.h
  target/c166/{cpu.h,insn.decode,translate.c,interrupt.c}
A Trace line precedes dispatch. Even with one instruction per TB it is not
proof of retirement. Use adjacent entries and independently check returns.
"""
import re

TRACE = re.compile(
    r"\bTrace 0: \S+ \[[0-9a-fA-F]+/([0-9a-fA-F]{1,16})/"
    r"([0-9a-fA-F]{1,8})/([0-9a-fA-F]{1,8})\]"
)
GAP = 0xffffffff


def trace_pc(line):
    m = TRACE.search(line)
    if not m:
        return GAP
    pc, flags, cflags = (int(field, 16) for field in m.groups())
    # CF_COUNT_MASK must be 1, CF_NO_GOTO_TB set, no debugger single-step.
    # Reject idle, odd-word replay, unsegmented or crossed segments.
    if (cflags & 0xbff) != 0x201 or flags & 0x6c0 or pc > 0xffffff or pc & 1:
        return GAP
    return pc


def set_observation(qmp, enabled):
    # HMP changes TCG logging/granularity only. Check actual cflags as well,
    # since the update on a running CPU is asynchronous.
    if enabled:
        qmp.hmp("one-insn-per-tb on")
        qmp.hmp("log int,guest_errors,exec,nochain")
    else:
        qmp.hmp("log int,guest_errors")
        qmp.hmp("one-insn-per-tb off")
