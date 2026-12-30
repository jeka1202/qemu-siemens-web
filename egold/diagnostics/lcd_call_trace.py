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


# Width rules for non-control fall-through, from insn.decode (imm16/next_word).
# Unallocated opcodes and nonordinary processor modes break a chain.
INVALID = {0x3b, 0x85, 0x8b, 0x8c, 0x95, 0xc1, 0xc7, 0xe3, 0xe5, 0xf5, 0xf8, 0xf9}
CALLS = {0xca: "CALLA", 0xbb: "CALLR", 0xda: "CALLS", 0xe2: "PCALL", 0xab: "CALLI"}
RETURNS = {0xcb: "RET", 0xdb: "RETS", 0xeb: "RETP"}
PAIR = {"CALLA": "RET", "CALLR": "RET", "CALLS": "RETS", "PCALL": "RETP", "CALLI": "RET"}
BASE = 0x800000
FW24 = "e4d2ce52008ba703ad9c03163f0806e3f3d72d5fd44f4ad08abd51884750948f"
ERROR_RGB = "17913accf85a3a6adedc78f6087e23e3f71d6b637bab60b9270bef3387b37052"


def edge(image, base, pc, dest):
    """Candidate only. Require a one-instruction successor, never a static scan.

    The caller provides a segmented, ordinary image window. Only instruction
    starts from the bounded LCD history are considered. No indirect operand,
    comparison, guest memory, register or stack access.
    """
    offset = pc - base
    if not (0 <= offset < len(image) - 1 and base <= dest < base + len(image)):
        return "gap", 0
    op = image[offset]
    width = 4 if op & 15 in (2, 3, 4, 5, 6, 7, 10) else 2
    cont = pc + width
    if (op in INVALID or offset + width > len(image) or (pc ^ cont) >> 16
            or (pc | dest) & 1 or op in (0x9b, 0xfb, 0x87, 0x97, 0xb7)):
        return "gap", 0
    if op in RETURNS:
        return RETURNS[op], 0
    if pc == dest:
        # Dispatch can be retried. Do not count a duplicate as a call.
        return "repeat", 0
    segment = pc & 0xff0000
    if op in (0xab, 0x9c):  # indirect; the actual target cannot be predicted
        if dest == cont:
            return "ambiguous" if op == 0xab else "step", 0
        if dest & 0xff0000 != segment:
            return "gap", 0
        return ("CALLI", cont) if op == 0xab else ("step", 0)
    if op in (0xca, 0xda, 0xe2, 0xea, 0xfa):
        high = image[offset + 1]
        target = (high << 16 if op in (0xda, 0xfa) else segment) | (
            image[offset + 2] | image[offset + 3] << 8)
        conditional = op in (0xca, 0xea) and high & 0xf8
    elif op == 0xbb or op & 15 == 13 or op in (0x8a, 0x9a, 0xaa, 0xba):
        rel = image[offset + (1 if width == 2 else 2)]
        target = segment | ((cont + 2 * (rel if rel < 128 else rel - 256)) & 0xffff)
        conditional = op not in (0xbb, 0x0d)
    else:
        return ("step" if dest == cont else "gap"), 0
    if dest == target:
        if op in CALLS and target == cont:
            return "ambiguous", 0
        return (CALLS[op], cont) if op in CALLS else ("step", 0)
    return ("step" if conditional and dest == cont else "gap"), 0
