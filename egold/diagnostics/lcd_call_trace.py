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


IRQ = re.compile(r"c166: interrupt (\d+) at ([0-9a-fA-F]{6}), level \d+")
CD = re.compile(r"egold-pcf8812-cd command=([01])\b")
ROUTE = re.compile(r"egold-pcf8812-route selected=1 command=0 reset=0 framed=0 words=1\b")
MARK = re.compile(r"egold-pcf8812-aggregate bytes=(\d+) virtual_ns=(\d+)\b")
LIMIT = 2_000_000
CONTEXT = 32768


@dataclass(frozen=True)
class Interrupt:
    vector: int
    resume: int


@dataclass(frozen=True)
class Page:
    cd: int
    first: int
    last: int
    ns: int


# QEMU 09e8144 accel/tcg/cpu-exec.c:521-544 and translate-all.c:694-739.
# A matching "Stopped ... before" explicitly cancels the preceding dispatch.
# A rewound IO attempt must be followed by the same PC with MEMI_ONLY|NOIRQ.
STOP = re.compile(r"Stopped execution of TB chain before (\S+) \[([a-fA-F0-9]{1,16})\]")
REWIND = re.compile(r"cpu_io_recompile: rewound execution of TB to ([a-fA-F0-9]{1,16})\b")


def dispatches(lines, counts):
    """Never collapse identical PCs based on repetition alone."""
    pending = rewind = None
    for line in lines:
        if not any(item in line for item in ("Trace ", "c166:", "egold-pcf8812-",
                                             "Stopped execution", "cpu_io_recompile:", "egold-display-control", "egold-display-nor")):
            continue
        if pending is not None:
            stop = STOP.search(line)
            io = REWIND.search(line)
            if stop or io:
                previous = trace_pc(pending)
                if stop and previous == int(stop[2], 16) and (
                        f"Trace 0: {stop[1]} [" in pending):
                    counts["stopped_before_start"] += 1
                    pending = None
                    continue
                if io and previous == int(io[1], 16):
                    rewind = previous
                    pending = None
                    continue
            yield pending
            pending = None
        if rewind is not None:
            retry = TRACE.search(line)
            if (retry and trace_pc(line) == rewind and
                    int(retry[3], 16) & 0x11000 == 0x11000):
                counts["recompiled_io"] += 1
            else:
                yield "Trace unmatched rewind"
            rewind = None
        if "Trace " in line:
            pending = line
        elif "Stopped execution" in line or "cpu_io_recompile:" in line:
            yield "Trace unmatched stop"
        else:
            yield line
    if pending is not None:
        yield pending
    if rewind is not None:
        yield "Trace unfinished rewind"


def collect(lines, control_events=None, control_stats=None,nor_events=None,nor_stats=None):
    """Require the complete observed 16 x 102 curve in one epoch.

    CD changes are synchronous in lcd_handle_cd, SSC completion is timed,
    and write_ram_bytes runs on a separate worker. Keep those anchors apart.
    """
    pcs = array("I")
    irqs = {}
    pages = []
    cd = first = last = -1
    words = 0
    previous_trace=False
    for line in lines:
        was_trace=previous_trace
        previous_trace="Trace " in line
        if nor_events is not None and line.startswith("egold-display-nor "):
            m=re.fullmatch(r"egold-display-nor ns=(-?\d+) event=(setup|submit|complete) failed=([01])\s*",line)
            if not m:nor_stats["rejected"]+=1;continue
            nor_stats[m[2]]+=1
            nor_stats["failed"]+=int(m[3])
            if len(nor_events)<4096:
                nor_events.append((len(pcs)-1,int(m[1]),m[2],int(m[3])))
            else:nor_stats["truncated"]+=1
            continue
        if control_events is not None and line.startswith("egold-display-control "):
            if line.rstrip()=="egold-display-control truncated":
                control_stats["truncated"]+=1
                continue
            m=re.fullmatch(r"egold-display-control kind=([0-8])\s*",line)
            if m and was_trace and pcs and pcs[-1]<BASE and len(pcs)-1 not in control_events:
                control_events[len(pcs)-1]=int(m[1])
                control_stats["associated"]+=1
            else:control_stats["unassociated"]+=1
            continue
        if "Trace " in line:
            if len(pcs) >= LIMIT:
                raise ValueError("trace capacity")
            pcs.append(trace_pc(line))
        elif "c166: interrupt " in line:
            m = IRQ.search(line)
            if m:
                irqs[len(pcs)] = Interrupt(int(m[1]), int(m[2], 16))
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
    # Prefix counts at the call, used to localize breaks without emitting PCs.
    prefix: tuple


METRICS = ("joined_irq", "unpaired_irq", "rejected", "outside_window",
           "unexpected_edge", "retries", "unmatched_return")


def snapshot(stats):
    return tuple(stats[key] for key in METRICS)


def irq_spans(pcs, irqs, image, base, begin, end, anchors, exits=None):
    """Join an interrupted edge only across RETI to the logged resume PC.

    Never elide a display anchor. Low/unknown RETI sites, context switches
    and incomplete entries cannot prove continuity.
    """
    skips = {}
    pending = []
    for i in range(begin, end - 1):
        if i in irqs:
            pending.append((i, irqs[i].resume))
        if not pending:
            continue
        off = pcs[i] - base
        if 0 <= off < len(image) and image[off] == 0xfb:
            start, expected = pending.pop()
            if exits is not None:
                exits[start] = i+1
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
    health = {}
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
            call = Call(i, pc, dest, kind, cont, snapshot(stats))
            stack.append(call)
            candidates[PAIR[kind], cont].append(call)
        elif kind in ("gap", "ambiguous"):
            stack.clear()
            stats["gaps"] += 1
            if j in irqs:
                stats["unpaired_irq"] += 1
            elif GAP in (pc, dest):
                stats["rejected"] += 1
            elif not (base <= pc < base+len(image) and base <= dest < base+len(image)):
                stats["outside_window"] += 1
            else:
                stats["unexpected_edge"] += 1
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
                        if call.start not in health:
                            health[call.start] = dict(zip(
                                METRICS, (v-u for v, u in zip(snapshot(stats), call.prefix))))
            if not strict:
                stats["unmatched_return"] += 1
        i = j
    return found, stats, health


def _describe(pcs, pages, found, stats, health, other):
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
        "cd_and_first_route_continuous_pair": sum(
            any(c == d and ok for c, ok in found[p.cd] for d, _ in found[p.first]) for p in pages),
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
                "interval": health[call.start],
                "same_site_and_target_other_raster": sum(
                    pcs[i] == call.site and pcs[i+1] == call.target
                    for i in range(max(0, other[0].cd - 8192), other[-1].last)),
                "covers_both_first_anchors": all(
                    any(c == call for c, _ in found[a]) for a in (first.cd, first.first)),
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


def entrance(pcs, irqs, image, base, start, group):
    """Inspect only the matched incoming edge through the first timed route.

    A lower-address excursion is opaque. Even an exact return to a direct
    CALLS continuation cannot identify the instructions executed there.
    """
    page = group[0]
    kind, continuation = edge(image, base, pcs[start], pcs[start+1])
    skips = irq_spans(pcs, irqs, image, base, start, page.first+1, {page.cd, page.first})
    counts = Counter()
    path = [pcs[start+1]]
    calls = []
    i = start+1
    while i < page.first:
        j = i+1
        while j in skips:
            counts["joined_irq"] += 1
            j = skips[j]
        if j in irqs:
            counts["unpaired_irq"] += 1
        pc = pcs[i]
        if base <= pc < base+len(image)-3 and pcs[j] < base:
            # Only classify the transition out of the image and the next
            # in-window dispatch. Do not read or decode lower memory.
            k = j
            while k < page.first and pcs[k] < base:
                k += 1
            off = pc-base
            direct = image[off] == 0xda and (
                image[off+1] << 16 | image[off+3] << 8 | image[off+2]) == pcs[j]
            if direct and pcs[k] == pc+4 and not any(j <= a < k for a in irqs):
                counts["opaque_calls_resumed"] += 1
            else:
                counts["other_lower_excursions"] += 1
            path.append(GAP)
            path.append(pcs[k])
            i = k
            continue
        step, ret = edge(image, base, pc, pcs[j])
        if ret:
            calls.append((PAIR[step], ret))
        elif step in RETURNS.values():
            if not calls or calls.pop() != (step, pcs[j]):
                counts["unmatched_returns"] += 1
        elif step != "step":
            counts["rejected" if GAP in (pc, pcs[j]) else "unexpected"] += 1
        path.append(pcs[j])
        i = j

    # The continuation can be observed independently of the inferred stack.
    # Stop the search at the same bound used for the enclosing intervals.
    stop = min(len(pcs), group[-1].last + CONTEXT + 1)
    resume = next((k for k in range(start+1, stop) if pcs[k] == continuation), None)
    phase = ("absent" if resume is None else "before_cd" if resume <= page.cd else
             "before_route" if resume <= page.first else "within_page" if resume <= page.last
             else "later")
    row = {
        "call": kind, "dispatches_to_cd": page.cd-start,
        "first_continuation": phase,
        "first_continuation_after_expected_return": (
            resume is not None and edge(image, base, pcs[resume-1], continuation)[0] == PAIR[kind]),
        "to_first_route": {key: counts[key] for key in (
            "joined_irq", "unpaired_irq", "opaque_calls_resumed", "other_lower_excursions",
            "unmatched_returns", "rejected", "unexpected")},
    }
    return row, path


def entry_boundary(paths, interrupts, continuations, image, base, pcs, pair):
    """Can the first difference explain the display path divergence?

    Count the recurrence of the two successors, with no branch addresses,
    directions, conditions, operands, or data. A lower PC is only a label.
    """
    common = 0
    for a, b in zip(*paths):
        if a != b or GAP in (a, b):
            break
        common += 1
    result = {"common_dispatch_prefix": common, "category": "incomplete"}
    if not common or any(common >= len(p) for p in paths):
        return result
    source = paths[0][common-1]
    successors = [p[common] for p in paths]
    if GAP in successors:
        return result
    result["before_both_continuations"] = all(
        resume not in path[:common+1] for resume, path in zip(continuations, paths))
    if any(any(i <= common for i in entries) for entries in interrupts):
        result["category"] = "unresolved_interrupt"
    elif source < base or source >= base+len(image):
        result["category"] = "source_outside_image"
    elif min(successors) < base:
        result["category"] = "leaves_image"
    else:
        op = image[source-base]
        kinds = [edge(image, base, source, dest)[0] for dest in successors]
        if op in RETURNS and all(k == RETURNS[op] for k in kinds):
            category = "return"
        elif op in (0xab, 0x9c):
            category = "indirect"
        elif (op == 0xea or op & 15 == 13 or op in (0x8a, 0x9a, 0xaa, 0xba)) and (
                kinds == ["step", "step"]):
            category = "conditional_jump"
        elif op == 0xca and set(kinds) == {"step", "CALLA"}:
            category = "conditional_call"
        else:
            category = "unresolved"
        result["category"] = category
    # A single difference repeated on both paths would not separate them.
    # Count immediate observed transitions only, without bridging any gap.
    result["windows"] = []
    for idx, group in enumerate(pair):
        cd = group[0].cd
        row = {}
        for label, start, end in (("before_cd", max(0, cd-8192), cd),
                                  ("raster", cd, group[-1].last)):
            events = Counter(pcs[k+1] for k in range(start, end) if pcs[k] == source)
            row[label] = {"same_successor": events[successors[idx]],
                          "other_successor": events[successors[1-idx]],
                          "all_observations": events.total()}
        result["windows"].append(row)
    return result


def irq_class(vector):
    if vector == 41:
        return "IC41"
    if vector in (45, 46, 47):
        return "SSC"
    if vector in (64, 65):
        return "TPU"
    return "other"


def compare_services(pcs, irqs, image, base, pair, chosen, spans):
    """Negative control for the two observed IC41 service paths.

    Only paired IC41 intervals in the two existing LCD windows. Cases contain
    both CD and the first transfer of at least one page. Controls contain
    neither marker (possibly other LCD activity). Keep partials separate.
    """
    pages = pair[0] + pair[1]
    intervals = {lo: hi for lo, hi in spans.items() if irqs[lo].vector == 41}
    rows = Counter()
    groups = {}
    truncated = Counter()
    paths = {}
    common_calls = None
    control_calls = set()
    for lo, hi in intervals.items():
        markers = [p for p in pages if lo <= p.cd <= p.first < hi]
        if markers:
            group = "both"
        elif any(lo <= p.cd < hi or lo <= p.first < hi for p in pages):
            group = "partial"
        else:
            group = "neither"
        groups[lo] = group
        rows[group] += 1
        # Drop only verified nested IRQ intervals without a CD or first
        # transfer. Unresolved nesting terminates the comparable prefix.
        i = lo
        path = []
        stop = min((p.cd for p in markers), default=hi)
        calls = set()
        while i < hi:
            if i != lo and i in irqs:
                if i not in spans or spans[i] >= hi or any(
                        i <= a < spans[i] for p in pages for a in (p.cd, p.first)):
                    break
                i = spans[i]
                continue
            path.append(pcs[i])
            if i+1 < stop and i+1 not in irqs:
                kind, continuation = edge(image, base, pcs[i], pcs[i+1])
                if continuation and kind != "CALLI":
                    calls.add((pcs[i], pcs[i+1]))
            i += 1
        if i != hi or GAP in path:
            truncated[group] += 1
        paths[lo] = path
        if group == "both":
            common_calls = calls if common_calls is None else common_calls & calls
        elif group == "neither":
            control_calls.update(calls)
    out = {"intervals": {key: rows[key] for key in ("both", "partial", "neither")},
           "incomplete_or_rejected": {key: truncated[key] for key in ("both", "partial", "neither")},
           "shared_direct_edges_before_cd": len(common_calls or ()),
           "shared_direct_edges_unseen_in_controls": len((common_calls or set())-control_calls)}
    if not all(k in paths for k in chosen):
        return out
    selected = [paths[k] for k in chosen]
    boundary = entry_boundary(selected, ((), ()), [irqs[k].resume for k in chosen],
                              image, base, pcs, pair)
    n = boundary["common_dispatch_prefix"]
    out["prefix_dispatches"] = n
    out["difference_category"] = boundary["category"]
    if n and all(len(path) > n and path[n] != GAP for path in selected):
        for label, seq in zip(("first_prefix", "second_prefix"), selected):
            hits = Counter(groups[k] for k, p in paths.items() if p[:n+1] == seq[:n+1])
            out[label] = {key: hits[key] for key in ("both", "partial", "neither")}
    return out


def covering_interrupts(pcs, irqs, image, base, pair, starts):
    """Look beyond C/D for RETI. Do not erase any handlers from the LCD path.

    Distinguish a cross-anchor interrupt from a failed context restore.
    Require an observed high-window RETI, properly nested IRQ markers and
    the exact expected PC as the very next accepted one-instruction TB.
    """
    rows = []
    first = []
    spans = {}
    for group, start in zip(pair, starts):
        page = group[0]
        begin = max(0, page.cd - CONTEXT)
        end = min(len(pcs), group[-1].last + CONTEXT + 1)
        exits = {}
        complete = irq_spans(pcs, irqs, image, base, begin, end, set(), exits)
        spans.update(complete)
        row = {}
        for label in ("cd", "first", "last"):
            anchors = [getattr(p, label) for p in group]
            row[label] = {category: sum(
                any(lo <= a < hi and irq_class(irqs[lo].vector) == category
                    for lo, hi in complete.items()) for a in anchors)
                for category in ("IC41", "SSC", "TPU", "other")}
        # Find the first actual IRQ inside the candidate entry, before either
        # its own continuation or the first CD. Do not require equal vectors.
        _, cont = edge(image, base, pcs[start], pcs[start+1])
        limit = next((i for i in range(start+1, end) if pcs[i] == cont), end)
        irq = next((i for i in range(start+1, min(limit, page.cd+1)) if i in irqs), None)
        first.append(irq)
        if irq is not None:
            event = irqs[irq]
            resume = complete.get(irq)
            observed = exits.get(irq)
            later = next((k for k in range(irq+1, end) if pcs[k] == event.resume), None)
            row["first_irq"] = {
                "category": irq_class(event.vector),
                "entry_offset": irq-start-1,
                "vector_at_standard_stride": pcs[irq] == event.vector*4,
                "reti_resume_match": resume is not None,
                "nested_marker_reti_observed": observed is not None,
                "reti_before_cd": observed is not None and observed <= page.cd,
                "expected_resume_seen_before_cd": later is not None and later <= page.cd,
                "expected_resume_seen_after_cd": later is not None and later > page.cd,
                "expected_resume_follows_reti": (
                    later is not None and base <= pcs[later-1] < base+len(image)
                    and image[pcs[later-1]-base] == 0xfb),
                "other_reti_to_expected_resume": (
                    observed is not None and later is not None and later > observed
                    and base <= pcs[later-1] < base+len(image) and image[pcs[later-1]-base] == 0xfb),
                "resume_before_continuation": resume is not None and resume < limit < end,
                "cd_before_resume": resume is not None and page.cd < resume,
                "first_route_before_resume": resume is not None and page.first < resume,
                "last_route_before_resume": resume is not None and page.last < resume,
                "nested_entries": sum(irq < k < resume for k in irqs) if resume is not None else None,
            }
        rows.append(row)
    result = {"rasters": rows}
    if None not in first:
        result["service_controls"] = compare_services(
            pcs, irqs, image, base, pair, first, spans)
        a, b = first
        result["same_vector"] = irqs[a].vector == irqs[b].vector
        result["same_expected_resume"] = irqs[a].resume == irqs[b].resume
        result["same_pre_irq_source"] = pcs[a-1] == pcs[b-1] != GAP
        result["same_path_to_first_irq"] = (
            GAP not in pcs[starts[0]+1:a] and
            pcs[starts[0]+1:a] == pcs[starts[1]+1:b])
    return result


def compare_entrances(pcs, irqs, image, base, pair, histories, windows):
    """Predeclared selection: one direct target, different sites, both LCD
    anchors inside a second-raster candidate. Do not presume the first call
    encloses either anchor. No endpoint or caller identifier is emitted.
    """
    left, right = windows
    second = pair[1][0]
    options = []
    for call, _ in histories[1][second.cd]:
        if call.kind == "CALLI" or not any(c == call for c, _ in histories[1][second.first]):
            continue
        matches = [e for e in left if e[1] == call.target]
        if len(matches) == 1 and matches[0][0] != call.site and any(e[2] == call.start for e in right):
            options.append((matches[0][2], call.start, call.target))
    result = {"qualifying_pairs": len(options)}
    if len(options) != 1:
        return result
    a, b, target = options[0]
    result["interrupt_coverage"] = covering_interrupts(pcs, irqs, image, base, pair, (a, b))
    result["second_pre_cd_target_hits"] = sum(e[1] == target for e in right)
    rows = []
    paths = []
    to_cd = []
    interrupts = []
    continuations = []
    for idx, start in enumerate((a, b)):
        row, sequence = entrance(pcs, irqs, image, base, start, pair[idx])
        paths.append(sequence)
        # PC equality is also meaningful outside the image without inferring
        # opcodes. Remove only independently verified IRQ intervals.
        cd = pair[idx][0].cd
        skips = irq_spans(pcs, irqs, image, base, start, cd+1, {cd})
        path = []
        unpaired = []
        i = start + 1
        while i <= cd:
            if i in skips:
                i = skips[i]
            else:
                if i in irqs:
                    unpaired.append(len(path))
                path.append(pcs[i])
                i += 1
        to_cd.append(path)
        interrupts.append(unpaired)
        continuations.append(edge(image, base, pcs[start], pcs[start+1])[1])
        row["to_cd_dispatches_excluding_joined_irq"] = len(path)
        row["to_cd_below_image"] = sum(pc < base for pc in path)
        row["to_cd_excluded_mode_or_gap"] = path.count(GAP)
        for name in ("cd", "first"):
            anchor = getattr(pair[idx][0], name)
            row[name + "_inside_pair"] = any(c.start == start for c, _ in histories[idx][anchor])
        rows.append(row)
    result["incoming"] = rows
    result["first_difference"] = entry_boundary(
        to_cd, interrupts, continuations, image, base, pcs, pair)
    common = 0
    for u, v in zip(*(reversed(path) for path in to_cd)):
        if u != v or GAP in (u, v):
            break
        common += 1
    result["shared_dispatch_suffix_to_cd"] = common
    result["same_dispatch_path_to_cd"] = common == len(to_cd[0]) == len(to_cd[1])
    # The high-image prefix stops at an unknown mode or lower excursion.
    identical = 0
    for u, v in zip(*paths):
        if GAP in (u, v) or u != v:
            break
        identical += 1
    result["shared_entry_prefix"] = identical
    result["identical_through_first_route"] = identical == len(paths[0]) == len(paths[1])
    return result


def compare(pcs, irqs, pages, image, base=BASE):
    pair = [pages[:8], pages[8:]]
    histories = []
    rasters = []
    for index, group in enumerate(pair):
        found, stats, health = scopes(pcs, irqs, group, image, base)
        histories.append(found)
        rasters.append(_describe(pcs, group, found, stats, health, pair[1-index]))
    comparisons = {}
    # Identify a shared immediate entry sequence independent of return
    # coverage. A repeated suffix of calls alone is not a caller chain.
    def direct_calls(anchor):
        out = []
        for i in range(max(0, anchor - 8192), anchor):
            kind, cont = edge(image, base, pcs[i], pcs[i+1])
            if cont and kind != "CALLI":
                out.append((pcs[i], pcs[i+1], i))
        return out

    for label in ("cd", "first"):
        a, b = [getattr(group[0], label) for group in pair]
        x, y = histories[0][a], histories[1][b]
        left, right = direct_calls(a), direct_calls(b)
        if label == "cd":
            comparisons["different_entrances"] = compare_entrances(
                pcs, irqs, image, base, pair, histories, (left, right))
        shared = 0
        for u, v in zip(reversed(left), reversed(right)):
            if u[:2] != v[:2]:
                break
            shared += 1
        boundary = None
        if shared < min(len(left), len(right)):
            u, v = left[-shared-1], right[-shared-1]
            boundary = {
                "same_target": u[1] == v[1],
                "first_edge_occurrences_in_second_window": sum(p[:2] == u[:2] for p in right),
                "second_edge_occurrences_in_first_window": sum(p[:2] == v[:2] for p in left),
                "first_edge_encloses_anchor": any(
                    c.start == u[2] for c, _ in x),
                "second_edge_encloses_anchor": any(
                    c.start == v[2] for c, _ in y),
            }
        comparisons[label] = {
            "preceding_different_direct_pair": boundary,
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
    for i, group in enumerate(pair):
        other = pair[1-i]
        other_calls = direct_calls(other[0].cd)
        for (call, _), row in zip(histories[i][group[0].cd],
                                  rasters[i]["cd"]["first_page_pairs_inside_out"]):
            row["other_pre_cd_direct_target_hits"] = sum(
                dest == call.target for _, dest, _ in other_calls)
            row["other_pre_cd_direct_edge_hits"] = sum(
                e[:2] == (call.site, call.target) for e in other_calls)
    return {"rasters": rasters, "comparison": comparisons}


def verify_image(image):
    if len(image) != BASE or hashlib.sha256(image).hexdigest() != FW24:
        raise ValueError("exact C55 FW24 required")


def summarize_lower_window_coverage(pcs, pages, low_maps):
    """Count observed low-PC categories consistent in two topology snapshots.
    No byte/code reads, no arbitrary addresses or raw mappings returned.
    Snapshot consistency does not establish continuous mapping at execution.
    """
    if len(low_maps)!=2 or len(pages)!=16:
        return {"available":False,"snapshot_count":len(low_maps)}
    def one(pc, ranges):
        hits=[kind for lo,hi,kind in ranges if lo<=pc<hi]
        return hits[0] if len(hits)==1 else "unknown"
    out=[]
    for page in (pages[0],pages[8]):
        for n in (2048,8192,32768):
            window=pcs[max(0,page.cd-n):page.cd]
            counts=Counter()
            for pc in window:
                if pc==GAP:
                    counts["rejected"]+=1
                elif BASE<=pc<2*BASE:
                    counts["high_window"]+=1
                elif 0<=pc<BASE:
                    aa,bb=(one(pc,regions) for regions in low_maps)
                    counts[aa if aa==bb else "snapshot_disagrees"]+=1
                else:counts["other"]+=1
            out.append({"raster":1 if page is pages[0] else 2,
                        "requested_entries":n,"retained_entries":len(window),"classes":dict(counts)})
    return {"available":True,"snapshot_count":2,"windows":out,
            "note":"Observed PC counts compatible with both topology samples, not verified memory contents or continuous mapping."}

def summarize_control_windows(pcs,pages,controls,stats):
    """Fixed class-only attempted-instruction counts, no targets or stack."""
    names=("CALLA","CALLR","CALLS","CALLI","PCALL","RET","RETS","RETP","RETI")
    result={"associated":stats["associated"],"unassociated":stats["unassociated"],
            "truncated":bool(stats["truncated"]),"windows":[]}
    for raster,page in ((1,pages[0]),(2,pages[8])):
        for width in (2048,8192,32768):
            lo=max(0,page.cd-width)
            counts=Counter(names[k] for i,k in controls.items() if lo<=i<page.cd)
            result["windows"].append({"raster":raster,"retained_entries":page.cd-lo,
                                      "category_counts":dict(counts)})
    result["note"]="Associated category marker denotes attempted execution of one decoded control instruction, not retirement or a verified call stack."
    return result

def summarize_display_ram_return_endpoints(pcs,irqs,pages,image,controls,low_maps):
    """Check only observed high-CFI CALLS → RAM and marked RAM RETS → high.
    Require matching static direct destination and observed continuation.
    Private PCs/targets never leave this function. Endpoint agreement is
    not a continuous stack or proof of the fetched source instruction.
    """
    if len(low_maps)!=2:return {"available":False}
    def stable_ram(pc):
        return 0<=pc<BASE and all(
            [kind for lo,hi,kind in ranges if lo<=pc<hi]==["ram"] for ranges in low_maps)
    rows=[]
    for raster,page in ((1,pages[0]),(2,pages[8])):
        for width in (8192,32768):
            begin=max(0,page.cd-width)
            pending=defaultdict(list);counts=Counter()
            for i in range(begin,page.cd-1):
                pc,dest=pcs[i],pcs[i+1]
                if pc==GAP or dest==GAP:
                    counts["rejected_boundaries"]+=1
                    pending.clear()
                    continue
                if i+1 in irqs:
                    counts["interrupt_boundaries"]+=1
                    # Never connect across an unresolved interrupt.
                    pending.clear()
                    continue
                off=pc-BASE
                if (0<=off<=len(image)-4 and not (pc|dest)&1 and
                    (pc>>16)==((pc+4)>>16) and image[off]==0xda and stable_ram(dest)):
                    # CALLS direct segmented destination, only actual
                    # adjacent observed entry, never a raw disassembly.
                    target=(image[off+1]<<16)|(image[off+2]|image[off+3]<<8)
                    if target==dest:
                        counts["observed_high_to_ram_calls_candidates"]+=1
                        pending[pc+4].append(i)
                if controls.get(i)==6 and stable_ram(pc) and BASE<=dest<2*BASE:
                    counts["marked_ram_rets_to_high"]+=1
                    matches=pending.get(dest,[])
                    if len(matches)==1:
                        counts["unique_endpoint_pairs"]+=1
                        pending.pop(dest,None)
                    elif matches:
                        counts["ambiguous_endpoint_pairs"]+=1
                        pending.pop(dest,None)
                    else:counts["no_same_window_candidate"]+=1
            rows.append({"raster":raster,"retained_entries":page.cd-begin,
                         "counts":dict(counts)})
    return {"available":True,"windows":rows,
        "note":"Observed endpoints and snapshot-compatible RAM only. Interrupts and rejected entries break candidate history. No raw targets, instruction words, stack or values exported."}

def summarize_display_ram_boundaries(pcs,irqs,pages,image,controls,low_maps):
    """Category-only crossing analysis in earlier display context.
    Classify the original ordinary image's observed source first opcode,
    not runtime memory or a branch decision. No operand/target exported.
    """
    if len(low_maps)!=2:return {"available":False}
    def stable_ram(pc):
        return 0<=pc<BASE and all(
            [kind for lo,hi,kind in ranges if lo<=pc<hi]==["ram"] for ranges in low_maps)
    rows=[]
    classes={0xda:"CALLS",0xfa:"JMPS",0x9c:"JMPI",0xab:"CALLI",0xea:"JMPA",
             0xca:"CALLA",0xbb:"CALLR",0xcb:"RET",0xdb:"RETS",0xeb:"RETP",0xfb:"RETI"}
    for raster,page in ((1,pages[0]),(2,pages[8])):
        for width in (8192,32768):
            begin=max(0,page.cd-width)
            incoming=Counter();outgoing=Counter()
            for i in range(begin,page.cd-1):
                pc,dest=pcs[i],pcs[i+1]
                if pc==GAP or dest==GAP:continue
                if BASE<=pc<2*BASE and stable_ram(dest):
                    if i+1 in irqs:
                        incoming["interrupt_marker"]+=1
                        continue
                    off=pc-BASE
                    if off>=len(image):continue
                    op=image[off]
                    kind=classes.get(op,"JMPR" if op&15==13 else "other")
                    if op in (0xda,0xfa) and off+4<=len(image):
                        target=(image[off+1]<<16)|(image[off+2]|image[off+3]<<8)
                        kind+="_matching_observed_destination" if target==dest else "_destination_unconfirmed"
                    incoming[kind]+=1
                elif stable_ram(pc) and BASE<=dest<2*BASE:
                    outgoing["marked_RETS" if controls.get(i)==6 else
                             "interrupt_marker" if i+1 in irqs else "other_or_unobserved"]+=1
            rows.append({"raster":raster,"retained_entries":page.cd-begin,
                         "incoming_categories":dict(incoming),"outgoing_categories":dict(outgoing)})
    return {"available":True,"windows":rows,
            "note":"Observed adjacent crossing and static original first-opcode class only. No addresses, operands, instruction bytes or actual runtime data. Mapping sampled, not continuously verified."}

def summarize_display_ram_return_intervals(pcs,irqs,pages,image,controls,low_maps,nor_events=None):
    """Structural coverage of low RAM intervals between observed far-return endpoints.
    Compare sequence equality only; neither PCs nor sequence digests are emitted.
    This is not a scheduler identification or restored stack.
    """
    if len(low_maps)!=2:return {"available":False}
    def stable_ram(pc):
        return 0<=pc<BASE and all(
            [kind for lo,hi,kind in ranges if lo<=pc<hi]==["ram"] for ranges in low_maps)
    def inspect(window_end):
        begin=max(0,window_end-32768);sequences=Counter();stats=Counter();lengths=[]
        active=None
        for i in range(begin,window_end-1):
            pc,dest=pcs[i],pcs[i+1]
            if pc==GAP or dest==GAP or i+1 in irqs:
                if active is not None:stats["interrupted_or_rejected"]+=1
                active=None;continue
            if active is not None:
                if not stable_ram(pc):
                    stats["incomplete"]+=1;active=None
                elif stable_ram(dest):
                    active.append(dest)
                    if len(active)>8192:
                        stats["length_limit"]+=1;active=None
                else:
                    if BASE<=dest<2*BASE and controls.get(i)==6:
                        # Sequence identity in private temporary variables.
                        sequences[tuple(active)]+=1
                        lengths.append(len(active));stats["complete_candidates"]+=1
                    else:stats["other_exit"]+=1
                    active=None
            off=pc-BASE
            if (0<=off<len(image) and image[off]==0xdb and stable_ram(dest)):
                stats["entry_candidates"]+=1
                active=[dest]
        if active is not None:stats["incomplete"]+=1
        return {"retained_entries":window_end-begin, "counts":dict(stats),
                "unique_sequences":len(sequences),
                "min_entries":min(lengths,default=None),"max_entries":max(lengths,default=None)},sequences
    a,aa=inspect(pages[0].cd);b,bb=inspect(pages[8].cd)
    shared=set(aa)&set(bb)
    # Count exact recurrence of the second-only complete RAM sequences
    # across the already captured *early display* trace. Only compare
    # sequence identity and endpoints; never emit the sequence or digest.
    recurrence=[]
    for sig in sorted((k for k in bb if k not in shared),key=lambda k:(len(k),-bb[k])):
        phases=Counter();overlap=Counter();with_event=Counter()
        length=len(sig)
        for i in range(1,len(pcs)-length):
            if pcs[i]!=sig[0] or tuple(pcs[i:i+length])!=sig:continue
            last=i+length-1
            prev=pcs[i-1];dest=pcs[last+1];off=prev-BASE
            if not (0<=off<len(image) and image[off]==0xdb and
                    controls.get(last)==6 and BASE<=dest<2*BASE):continue
            if any(j in irqs for j in range(i,last+2)):continue
            if last<pages[0].cd:phase="before_first_cd"
            elif pages[0].cd<=i and last<=pages[7].last:phase="first_raster"
            elif pages[7].last<i and last<pages[8].cd:phase="between_rasters"
            elif pages[8].cd<=i and last<=pages[15].last:phase="second_raster"
            elif pages[15].last<i:phase="after_second_raster"
            else:phase="crosses_phase_boundary"
            phases[phase]+=1
            if nor_events is not None:
                inside=[(category,failed) for ordinal,ns,category,failed in nor_events
                        if i<=ordinal<=last]
                if inside:with_event["any"]+=1
                for category in set(x[0] for x in inside):with_event[category]+=1
                for category,failed in inside:
                    overlap[category]+=1
                    overlap["failed"]+=failed
        row={"ram_entries":length,"second_window_instances":bb[sig],
             "exact_interval_instances_by_phase":dict(phases)}
        if nor_events is not None:
            row["ordinary_nor_in_interval"]={"intervals_with_event":dict(with_event),
                "event_counts":dict(overlap)}
        recurrence.append(row)
    return {"available":True,"rasters":[a,b],
        "second_only_recurrence":recurrence,
        "shared_sequence_types":len(shared),
        "first_only_types":len(set(aa)-shared),"second_only_types":len(set(bb)-shared),
        "first_shared_instances":sum(aa[key] for key in shared),
        "second_shared_instances":sum(bb[key] for key in shared),
        "note":"Adjacent original-image RETS-class high entry, snapshot-compatible RAM sequence, adjacent marked RETS to high exit, excluding observed IRQ/gaps. Counts only, not physical instruction contents or causal."}

def summarize(lines, image, low_maps=(),control_kind=False,nor_categories=False):
    verify_image(image)
    counts = Counter()
    controls={} if control_kind else None
    ctrl_stats=Counter();nor_stats=Counter();nor_events=[] if nor_categories else None
    pcs, irqs, pages = collect(dispatches(lines, counts),controls,ctrl_stats,nor_events,nor_stats)
    extra={"ram_control_categories":summarize_control_windows(pcs,pages,controls,ctrl_stats),
           "ram_return_endpoint_pairs":summarize_display_ram_return_endpoints(pcs,irqs,pages,image,controls,low_maps),
           "ram_crossing_categories":summarize_display_ram_boundaries(pcs,irqs,pages,image,controls,low_maps),
           "ram_return_intervals":summarize_display_ram_return_intervals(pcs,irqs,pages,image,controls,low_maps,nor_events)} if control_kind else {}
    if nor_categories:extra["ordinary_nor_category_counts"]={"counts":dict(nor_stats),"retained":len(nor_events)}
    return {**extra,"stopped_before_start": counts["stopped_before_start"],
            "recompiled_io": counts["recompiled_io"], "dispatch_records": len(pcs), "rejected_records": pcs.count(GAP),
            "verified_blocks": len(pages), "lower_window_coverage":summarize_lower_window_coverage(pcs,pages,low_maps), **compare(pcs, irqs, pages, image)}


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
        "linear_full_high_window_samples": sum(r.get("full_linear") is True for r in screens),
        "romd_samples": sum(r.get("known_romd") is True for r in screens),
        "low_topology_samples": [{"requested_ns":r.get("requested_ns"),
            "observed_after_ns":r.get("topology_observed_after_ns"),
            "classification":r["display_memory_topology"]["low_topology"]}
            for r in screens if "low_topology" in r.get("display_memory_topology", {})],

        "host_error": "error_type" in report,
        "display": report.get("lcd_calls"),
    }
