"""C55 display observation. Only the public aggregate may leave the runner.

QEMU 09e814446e3298949f6344800fcb4058496d7aed:
  accel/tcg/{cpu-exec,cpu-exec-common}.c, include/exec/translation-block.h
  target/c166/{cpu.h,insn.decode,translate.c,interrupt.c}
A Trace line precedes dispatch. Even with one instruction per TB it is not
proof of retirement. Use adjacent entries and independently check returns.
"""
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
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


IRQ = re.compile(r"c166: interrupt \d+ at ([0-9a-fA-F]{6}), level \d+")
CD = re.compile(r"egold-pcf8812-cd command=([01])\b")
ROUTE = re.compile(r"egold-pcf8812-route selected=1 command=0 reset=0 framed=0 words=1\b")
MARK = re.compile(r"egold-pcf8812-aggregate bytes=(\d+) virtual_ns=(\d+)\b")
LIMIT = 2_000_000
CONTEXT = 32768


@dataclass(frozen=True)
class Page:
    cd: int
    first: int
    last: int
    ns: int


def collect(lines):
    """Require the complete observed 16 x 102 curve in one epoch.

    CD changes are synchronous in lcd_handle_cd, SSC completion is timed,
    and write_ram_bytes runs on a separate worker. Keep those anchors apart.
    """
    pcs = array("I")
    irqs = {}
    pages = []
    cd = first = last = -1
    words = 0
    for line in lines:
        if "Trace " in line:
            if len(pcs) >= LIMIT:
                raise ValueError("trace capacity")
            pcs.append(trace_pc(line))
        elif "c166: interrupt " in line:
            m = IRQ.search(line)
            if m:
                irqs[len(pcs)] = int(m[1], 16)
            else:
                pcs.append(GAP)
        elif "c166: trap " in line:
            pcs.append(GAP)
        elif "egold-pcf8812-" in line:
            if "egold-pcf8812-reset" in line:
                if pages or words:
                    raise ValueError("reset between pages")
                cd = -1
            elif m := CD.search(line):
                cd = len(pcs) - 1 if m[1] == "0" else -1
            elif ROUTE.search(line):
                if not words:
                    first = len(pcs) - 1
                    data_cd = cd
                if cd != data_cd or cd < 0:
                    raise ValueError("unanchored data")
                words += 1
                last = len(pcs) - 1
            elif m := MARK.search(line):
                count, ns = map(int, m.groups())
                if count == len(pages) * 102:
                    continue
                if (count != (len(pages) + 1) * 102 or words != 102 or len(pages) >= 16
                        or not 450_000_000 <= ns <= 675_000_000
                        or (pages and (pages[-1].ns >= ns or pages[-1].last >= data_cd))):
                    raise ValueError("incomplete display epoch")
                pages.append(Page(data_cd, first, last, ns))
                words = 0
                cd = -1
    if len(pages) != 16 or words:
        raise ValueError("incomplete raster")
    return pcs, irqs, pages


@dataclass(frozen=True)
class Call:
    start: int
    site: int
    target: int
    kind: str
    continuation: int


def irq_spans(pcs, irqs, image, base, begin, end, anchors):
    """Join an interrupted edge only across RETI to the logged resume PC.

    Never elide a display anchor. Low/unknown RETI sites, context switches
    and incomplete entries cannot prove continuity.
    """
    skips = {}
    pending = []
    for i in range(begin, end - 1):
        if i in irqs:
            pending.append((i, irqs[i]))
        if not pending:
            continue
        off = pcs[i] - base
        if 0 <= off < len(image) and image[off] == 0xfb:
            start, expected = pending.pop()
            if pcs[i + 1] == expected and not any(start <= a <= i for a in anchors):
                skips[start] = i + 1
            else:
                pending.clear()
    return skips


def scopes(pcs, irqs, pages, image, base):
    """Return private enclosing intervals, innermost first.

    Exact nesting requires a gap-free modeled path. Endpoint-only intervals
    just pair a predicted continuation with a later compatible return. They
    must never be described as a reconstructed stack.
    """
    anchors = {a for p in pages for a in (p.cd, p.first, p.last)}
    begin = max(0, min(anchors) - CONTEXT)
    end = min(len(pcs), max(anchors) + CONTEXT + 1)
    skips = irq_spans(pcs, irqs, image, base, begin, end, anchors)
    found = {a: [] for a in anchors}
    stack = []
    candidates = defaultdict(list)
    stats = Counter()
    i = begin
    while i + 1 < end:
        j = i + 1
        while j in skips:
            stats["joined_irq"] += 1
            j = skips[j]
        pc, dest = pcs[i], pcs[j]
        kind, cont = edge(image, base, pc, dest)
        if j in irqs:
            kind, cont = "gap", 0
        if cont:
            call = Call(i, pc, dest, kind, cont)
            stack.append(call)
            candidates[PAIR[kind], cont].append(call)
        elif kind in ("gap", "ambiguous"):
            stack.clear()
            stats["gaps"] += 1
        elif kind == "repeat":
            stats["retries"] += 1
            stack.clear()
        elif kind in RETURNS.values():
            bucket = candidates.get((kind, dest))
            call = bucket.pop() if bucket else None
            strict = bool(stack and call == stack[-1])
            if strict:
                stack.pop()
            else:
                stack.clear()
            if call:
                for a in anchors:
                    if call.start < a < i:
                        found[a].append((call, strict))
        i = j
    return found, stats


def _describe(pcs, pages, found, stats):
    """Project only fixed category names, counts and booleans."""
    first = pages[0]
    result = {
        "first_block_ns": first.ns,
        "last_block_ns": pages[-1].ns,
        "cd_sites": len({pcs[p.cd] for p in pages}),
        "first_route_sites": len({pcs[p.first] for p in pages}),
        "cd_before_route": sum(p.cd < p.first for p in pages),
        "min_cd_to_route_dispatches": min(p.first - p.cd for p in pages),
        "max_cd_to_route_dispatches": max(p.first - p.cd for p in pages),
        "cd_and_first_route_share_pair": sum(
            any(c == d for c, _ in found[p.cd] for d, _ in found[p.first]) for p in pages),
        "known_transfer_landmark_before_first_data": sum(
            any(pc in (0x91aa50, 0x91aa68, 0x91aac4) for pc in pcs[p.cd:p.first+1])
            for p in pages),
        "joined_irq": stats["joined_irq"],
        "unmodelled_edges": stats["gaps"],
        "repeated_dispatches": stats["retries"],
    }
    for label in ("cd", "first"):
        indices = [getattr(p, label) for p in pages]
        rows = []
        for call, strict in found[indices[0]][:12]:
            site_hits = sum(any(c.site == call.site and c.target == call.target
                                for c, _ in found[a]) for a in indices)
            rows.append({
                "kind": call.kind,
                "dispatches_to_anchor": indices[0] - call.start,
                "direct_target_match": call.kind != "CALLI",
                "continuous_nesting": strict,
                "same_site_and_target_pages": site_hits,
                "pages_inside_one_invocation": sum(
                    any(c == call for c, _ in found[a]) for a in indices),
                "includes_final_route": any(c == call for c, _ in found[pages[-1].last]),
            })
        result[label] = {
            "first_page_pairs_inside_out": rows,
            "more_pairs": len(found[indices[0]]) > len(rows),
            "pages_with_pairs": sum(bool(found[a]) for a in indices),
            "pages_with_continuous_pairs": sum(any(ok for _, ok in found[a]) for a in indices),
        }
    return result


def compare(pcs, irqs, pages, image, base=BASE):
    pair = [pages[:8], pages[8:]]
    histories = []
    rasters = []
    for group in pair:
        found, stats = scopes(pcs, irqs, group, image, base)
        histories.append(found)
        rasters.append(_describe(pcs, group, found, stats))
    comparisons = {}
    # Identify a shared immediate entry sequence independent of return
    # coverage. A repeated suffix of calls alone is not a caller chain.
    def direct_calls(anchor):
        out = []
        for i in range(max(0, anchor - 8192), anchor):
            kind, cont = edge(image, base, pcs[i], pcs[i+1])
            if cont and kind != "CALLI":
                out.append((pcs[i], pcs[i+1]))
        return out

    for label in ("cd", "first"):
        a, b = [getattr(group[0], label) for group in pair]
        x, y = histories[0][a], histories[1][b]
        left, right = direct_calls(a), direct_calls(b)
        shared = 0
        for u, v in zip(reversed(left), reversed(right)):
            if u != v:
                break
            shared += 1
        comparisons[label] = {
            "direct_matches_in_preceding_8192": [len(left), len(right)],
            "consecutive_common_direct_matches_from_anchor": shared,
            "complete_history": min(a, b) >= 8192,
            "same_anchor_site": pcs[a] != GAP and pcs[a] == pcs[b],
            "same_page_anchor_sites": sum(
                pcs[getattr(p, label)] == pcs[getattr(q, label)] != GAP
                for p, q in zip(*pair)),
            "pairs_inside_out": [
                {"same_site": u.site == v.site, "same_target": u.target == v.target,
                 "both_continuous": ok1 and ok2}
                for (u, ok1), (v, ok2) in zip(x[:12], y[:12])],
        }
    return {"rasters": rasters, "comparison": comparisons}


def verify_image(image):
    if len(image) != BASE or hashlib.sha256(image).hexdigest() != FW24:
        raise ValueError("exact C55 FW24 required")


def summarize(lines, image):
    verify_image(image)
    pcs, irqs, pages = collect(lines)
    return {"dispatch_records": len(pcs), "rejected_records": pcs.count(GAP),
            "verified_blocks": len(pages), **compare(pcs, irqs, pages, image)}


def public_result(report):
    """Never serialize the generic cold-boot report or copy arbitrary fields."""
    captures = report.get("early_frame_samples", [])
    screens = [r for r in captures if r.get("size") == [101, 64]]
    return {
        "unchanged_image": report.get("unchanged_image") is True and report.get("sha256") == FW24,
        "trace_start_ns": report.get("display_trace_start_ns"),
        "trace_stop_ns": report.get("display_trace_stop_ns"),
        "size_limit": report.get("display_trace_size_limit", True),
        "blank_sample_after_first": any(r.get("requested_ns") == 495000000 and
                                        r.get("colors") == 1 for r in screens),
        "wrong_software_rgb_match": any(r.get("reference_match") is True for r in screens),
        "mapped_samples": sum(r.get("known_mapping") is True for r in screens),
        "romd_samples": sum(r.get("known_romd") is True for r in screens),
        "host_error": "error_type" in report,
        "display": report.get("lcd_calls"),
    }
