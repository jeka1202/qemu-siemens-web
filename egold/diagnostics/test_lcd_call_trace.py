"""Synthetic-only checks of the bounded LCD call/return observer."""
import json
import unittest

from collections import Counter
from lcd_call_trace import (
    BASE, GAP, Interrupt, Page, collect, compare, compare_services, covering_interrupts, dispatches,
    edge, entrance, entry_boundary, public_result, scopes, trace_pc, verify_image, summarize_control_windows, summarize_display_ram_return_endpoints, summarize_display_ram_boundaries, summarize_display_ram_return_intervals,
)


def tr(pc, flags=0, cflags=0x201):
    return f"Trace 0: private_host [00000000/{pc:016x}/{flags:08x}/{cflags:08x}]"


def synthetic():
    # Two different outer CALLA sites enter the same synthetic display loop.
    # Its eight CALLR invocations share a site and each encloses exactly one
    # CD change followed by 102 timed data routes. No real program input.
    code = bytearray(128)
    code[0:4] = code[8:12] = bytes.fromhex("ca002000")
    code[32:38] = bytes.fromhex("bb0f3dfecb00")  # CALLR, JMPR nz, RET
    code[64:72] = bytes.fromhex("cc00cc00cc00cb00")
    lines = ["egold-pcf8812-reset", "unrecognized private_marker 123"]
    for r in (0, 1):
        lines.append(tr(BASE + 8*r))
        for i in range(8):
            index = 8*r + i + 1
            lines.extend([tr(BASE+32), tr(BASE+64), "egold-pcf8812-cd command=0",
                          tr(BASE+66)])
            lines.extend(["egold-pcf8812-route selected=1 command=0 reset=0 framed=0 words=1"] * 102)
            lines.extend([tr(BASE+68), f"egold-pcf8812-aggregate bytes={102*index} virtual_ns={460000000+index}",
                          "egold-pcf8812-cd command=1", tr(BASE+70), tr(BASE+34)])
        lines.extend([tr(BASE+36), tr(BASE+8*r+4)])
    return code, lines


class TestLCD(unittest.TestCase):
    def test_ram_return_intervals_overlap(self):
        image=bytes.fromhex("db00")+bytes(14)
        pcs=[BASE,0x20000,0x20002,BASE+4,BASE,0x30000,0x30002,BASE+4]
        pages=[Page(4,4,4,0)]*8+[Page(8,8,8,1)]*8
        controls={2:6,6:6};maps=[[(0,0x80000,"ram")]]*2
        r=summarize_display_ram_return_intervals(pcs,{},pages,image,controls,maps)
        self.assertEqual(r["rasters"][0]["counts"]["complete_candidates"],1)
        self.assertEqual(r["rasters"][1]["counts"]["complete_candidates"],2)
        self.assertEqual(r["shared_sequence_types"],1)
        self.assertEqual(r["second_only_types"],1)
        self.assertEqual(r["second_only_recurrence"],[{"ram_entries":2,"second_window_instances":1,"exact_interval_instances_by_phase":{"between_rasters":1}}])
        nor=[(5,100,"setup",0),(6,101,"submit",0),(7,102,"complete",0)]
        n=summarize_display_ram_return_intervals(pcs,{},pages,image,controls,maps,nor)
        self.assertEqual(n["second_only_recurrence"][0]["ordinary_nor_in_interval"],
                         {"intervals_with_event":{"any":1,"setup":1,"submit":1},
                          "event_counts":{"setup":1,"submit":1,"failed":0}})

        q=summarize_display_ram_return_intervals(pcs,{2:Interrupt(41,0x20002)},pages,image,controls,maps)
        self.assertEqual(q["rasters"][0]["counts"]["interrupted_or_rejected"],1)
        self.assertEqual(q["rasters"][0]["unique_sequences"],0)
        self.assertNotIn(str(0x20000),json.dumps(r))

    def test_ram_crossing_categories(self):
        image=bytes.fromhex("fa020000")+bytes(12)
        pcs=[BASE,0x20000,0x20002,BASE+4]*2
        pages=[Page(4,4,4,0)]*8+[Page(8,8,8,1)]*8
        controls={2:6,6:6}
        maps=[[(0,0x80000,"ram")]]*2
        r=summarize_display_ram_boundaries(pcs,{},pages,image,controls,maps)
        self.assertEqual(r["windows"][0]["incoming_categories"],{"JMPS_matching_observed_destination":1})
        self.assertEqual(r["windows"][0]["outgoing_categories"],{"marked_RETS":1})
        q=summarize_display_ram_boundaries(pcs,{1:Interrupt(41,BASE+4)},pages,image,controls,maps)
        self.assertEqual(q["windows"][0]["incoming_categories"],{"interrupt_marker":1})
        self.assertNotIn(str(BASE),json.dumps(r))

    def test_ram_return_endpoint_pairs(self):
        image=bytes.fromhex("da020000")+bytes(12)
        pcs=[BASE,0x20000,0x20002,BASE+4]*2
        pages=[Page(4,4,4,0)]*8+[Page(8,8,8,1)]*8
        controls={2:6,6:6}
        maps=[[(0,0x80000,"ram")]]*2
        r=summarize_display_ram_return_endpoints(pcs,{},pages,image,controls,maps)
        self.assertEqual(r["windows"][0]["counts"]["unique_endpoint_pairs"],1)
        self.assertEqual(r["windows"][2]["counts"]["unique_endpoint_pairs"],2)
        q=summarize_display_ram_return_endpoints(pcs,{1:Interrupt(41,BASE+4)},pages,image,controls,maps)
        self.assertEqual(q["windows"][0]["counts"]["no_same_window_candidate"],1)
        self.assertNotIn(str(BASE),json.dumps(r))

    def test_low_control_category_association(self):
        _, lines=synthetic()
        seq=[tr(0x1234),"egold-display-control kind=0","egold-display-control kind=5",
             tr(BASE),"egold-display-control kind=2","egold-display-control truncated"]+lines
        controls={};stats=Counter()
        pcs,_,pages=collect(dispatches(seq,Counter()),controls,stats)
        r=summarize_control_windows(pcs,pages,controls,stats)
        self.assertEqual(r["associated"],1)
        self.assertEqual(r["unassociated"],2)
        self.assertTrue(r["truncated"])
        self.assertEqual(r["windows"][0]["category_counts"],{"CALLA":1})
        self.assertNotIn("1234",json.dumps(r))

    def test_different_outer_same_inner(self):
        image, lines = synthetic()
        pcs, irqs, pages = collect(lines)
        result = compare(pcs, irqs, pages, image)
        for label in ("cd", "first"):
            pairs = result["comparison"][label]["pairs_inside_out"]
            boundary = result["comparison"][label]["preceding_different_direct_pair"]
            self.assertTrue(boundary["same_target"] and boundary["second_edge_encloses_anchor"])
            self.assertEqual([p["same_site"] for p in pairs], [True, False])
            self.assertTrue(all(p["same_target"] and p["both_continuous"] for p in pairs))
            for row in result["rasters"]:
                detail = row[label]["first_page_pairs_inside_out"]
                self.assertEqual([p["kind"] for p in detail], ["CALLR", "CALLA"])
                self.assertEqual([p["pages_inside_one_invocation"] for p in detail], [1, 8])
                self.assertEqual([p["same_site_and_target_pages"] for p in detail], [8, 8])
        divergence = result["comparison"]["different_entrances"]
        self.assertEqual(divergence["qualifying_pairs"], 1)
        self.assertTrue(divergence["identical_through_first_route"])
        self.assertTrue(divergence["same_dispatch_path_to_cd"])
        self.assertTrue(all(row["first_inside_pair"] and row["cd_inside_pair"]
                            for row in divergence["incoming"]))
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(str(BASE), json.dumps(result))

    def test_cancelled_dispatches(self):
        start = tr(BASE)
        stopped = f"Stopped execution of TB chain before private_host [{BASE:016x}]"
        rewind = f"cpu_io_recompile: rewound execution of TB to {BASE:016x}"
        retry = tr(BASE, cflags=0x11201)
        counts = Counter()
        result = list(dispatches([start, stopped, start, rewind, retry, start, start], counts))
        self.assertEqual(result, [retry, start, start])
        self.assertEqual(counts, {"stopped_before_start": 1, "recompiled_io": 1})
        # A nonmatching marker or an interposed event is a hard boundary.
        for lines in ([start, stopped.replace("private_host", "other")],
                      [start, rewind, start], [start, rewind, tr(BASE+2, cflags=0x11201)],
                      [start, "egold-pcf8812-cd command=0", stopped]):
            self.assertTrue(any(trace_pc(line) == GAP for line in dispatches(lines, Counter())
                                if "Trace " in line))

    def test_replay_correction_preserves_all_lcd_anchors(self):
        image, lines = synthetic()
        replay = []
        for line in lines:
            if line == tr(BASE+64):
                replay.extend([line, f"Stopped execution of TB chain before private_host [{BASE+64:016x}]"])
            replay.append(line)
        counts = Counter()
        pcs, irqs, pages = collect(dispatches(replay, counts))
        self.assertEqual(counts["stopped_before_start"], 16)
        self.assertEqual(compare(pcs, irqs, pages, image), compare(*collect(lines), image))
        # An unexplained repeat remains a break, even at the identical PC.
        indices = [line for line in replay if not line.startswith("Stopped execution")]
        actual = compare(*collect(dispatches(indices, Counter())), image)
        self.assertEqual(actual["rasters"][0]["cd"]["pages_with_continuous_pairs"], 0)

    def test_irq_can_cover_a_display_anchor(self):
        code = bytearray(96)
        code[0:4] = code[8:12] = bytes.fromhex("ca002000")
        code[48:50] = bytes.fromhex("fb00")
        trace = [BASE+i for i in (0, 32, 34, 40, 48, 36, 4, 50, 52, 54,
                                  8, 32, 34, 40, 50, 52, 48, 36, 12, 54)]
        trace[3] = trace[13] = 4*41
        pages = [[Page(7, 8, 9, 0)], [Page(14, 15, 19, 1)]]
        irqs = {3: Interrupt(41, BASE+36), 13: Interrupt(41, BASE+36)}
        def result():
            return covering_interrupts(trace, irqs, code, BASE, pages, (0, 10))
        r = result()
        self.assertTrue(r["same_path_to_first_irq"] and r["same_expected_resume"])
        services = r["service_controls"]
        self.assertEqual(services["intervals"], {"both": 1, "neither": 1, "partial": 0})
        self.assertEqual(services["first_prefix"]["neither"], 1)
        self.assertEqual(services["second_prefix"]["both"], 1)
        self.assertEqual([x["cd"]["IC41"] for x in r["rasters"]], [0, 1])
        self.assertEqual([x["first_irq"]["cd_before_resume"] for x in r["rasters"]], [False, True])
        self.assertFalse(r["rasters"][1]["first_irq"]["last_route_before_resume"])
        trace[17] = BASE+38
        self.assertFalse(result()["rasters"][1]["first_irq"]["reti_resume_match"])
        self.assertEqual(result()["rasters"][1]["cd"]["IC41"], 0)

    def test_repeated_prefix_is_not_display_specific(self):
        code = bytearray(80)
        code[0:4] = bytes.fromhex("ca002000")
        pcs = [BASE+i for i in (0, 32, 48, 0, 32, 50, 0, 32, 50, 0, 32, 52)]
        irqs = {i: Interrupt(41, BASE+70) for i in range(0, 12, 3)}
        spans = {i: i+3 for i in irqs}
        pair = [[Page(2, 3, 4, 0)], [Page(8, 8, 9, 1)]]
        out = compare_services(pcs, irqs, code, BASE, pair, [0, 6], spans)
        self.assertEqual(out["intervals"], {"both": 1, "partial": 2, "neither": 1})
        self.assertEqual(out["shared_direct_edges_before_cd"], 1)
        self.assertEqual(out["shared_direct_edges_unseen_in_controls"], 0)
        self.assertEqual(out["second_prefix"], {"both": 1, "partial": 1, "neither": 0})

    def test_irq_marker_input(self):
        _, lines = synthetic()
        _, irqs, _ = collect(["c166: interrupt 41 at 800020, level 1"] + lines)
        self.assertEqual(irqs[0], Interrupt(41, BASE+32))

    def test_display_entry_boundary(self):
        def classify(op, interrupts=((), ()), origin=BASE, target=BASE+4):
            image = bytes([op, 1]) + bytes(12)
            paths = [[origin, BASE+2], [origin, target]]
            pcs = [BASE, BASE+2, BASE, BASE+4, BASE, BASE+4]
            groups = [[Page(2, 3, 3, 0)], [Page(5, 5, 5, 0)]]
            return entry_boundary(paths, interrupts, [BASE+8, BASE+10], image, BASE, pcs, groups)
        result = classify(0x3d)
        self.assertEqual(result["category"], "conditional_jump")
        self.assertEqual(result["windows"][1]["before_cd"]["other_successor"], 1)
        self.assertEqual(classify(0x0d)["category"], "unresolved")
        self.assertEqual(classify(0xdb)["category"], "return")
        self.assertEqual(classify(0x9c)["category"], "indirect")
        self.assertEqual(classify(0x3d, ((1,), ()))["category"], "unresolved_interrupt")
        self.assertEqual(classify(0x3d, origin=32)["category"], "source_outside_image")
        self.assertEqual(classify(0x3d, target=32)["category"], "leaves_image")
        self.assertEqual(classify(0x3d, target=GAP)["category"], "incomplete")

    def test_prior_return_is_not_active(self):
        code = bytearray(64)
        code[:4] = bytes.fromhex("ca002000")
        code[32:34] = bytes.fromhex("cb00")
        trace = [BASE+n for n in (0, 32, 4, 6, 8)]
        result, _ = entrance(trace, {}, code, BASE, 0, [Page(3, 4, 4, 0)])
        self.assertEqual(result["first_continuation"], "before_cd")
        self.assertTrue(result["first_continuation_after_expected_return"])

    def test_no_decoding_of_lower_excursions(self):
        code = bytearray(64)
        code[:4] = bytes.fromhex("ca002000")
        code[32:36] = bytes.fromhex("da002000")
        trace = [BASE, BASE+32, 32, 34, BASE+36, BASE+38, BASE+40]
        row, path = entrance(trace, {}, code, BASE, 0, [Page(5, 6, 6, 0)])
        self.assertEqual(row["to_first_route"]["opaque_calls_resumed"], 1)
        self.assertIn(GAP, path)
        trace[4] = BASE+38
        row, _ = entrance(trace, {}, code, BASE, 0, [Page(5, 6, 6, 0)])
        self.assertEqual(row["to_first_route"]["other_lower_excursions"], 1)

    def test_full_linear_coverage(self):
        from other_egold_cold import summarize_display_memory_map
        start = 'FlatView #0\n AS "memory", root: system\n'
        first = " 00800000-00bfffff (prio 0, romd): cfi-flash[syn]\n"
        second = " 00c00000-00ffffff (prio 0, romd): cfi-flash[syn] @00400000\n"
        def full(ranges):
            return summarize_display_memory_map(start+ranges, True)["full_linear"]
        self.assertTrue(full(first+second))
        self.assertFalse(full(first))
        self.assertFalse(full(first+second.replace("00400000", "00300000")))
        self.assertFalse(full(first+second+second))

    def test_damaged_epoch(self):
        _, lines = synthetic()
        for bad in (lines[:-20], lines[:10] + lines[11:],
                    lines[:10] + ["egold-pcf8812-reset"] + lines[10:],
                    lines[:5] + lines[6:]):
            with self.assertRaises(ValueError):
                collect(bad)

    def test_irq_resume(self):
        code = bytearray(64)
        code[:4] = bytes.fromhex("ca002000")
        code[32:38] = bytes.fromhex("cc00cc00cb00")
        code[48:50] = bytes.fromhex("fb00")
        trace = [BASE+n for n in (0, 32, 48, 34, 36, 4)]
        pages = [Page(1, 3, 3, 0)]
        for expected, strict in ((BASE+34, True), (BASE+38, False)):
            pairs, _, _ = scopes(trace, {2: Interrupt(41, expected)}, pages, code, BASE)
            self.assertEqual([ok for c, ok in pairs[1]], [strict])
        trace[-1] += 2
        self.assertFalse(scopes(trace, {}, pages, code, BASE)[0][1])

    def test_distinguish_control(self):
        self.assertEqual(edge(bytes.fromhex("bbfe00000000"), BASE, BASE, BASE+2)[0], "gap")
        code = bytes.fromhex("cc00bbfe")
        self.assertEqual(edge(code, BASE, BASE+2, BASE), ("CALLR", BASE+4))
        self.assertEqual(edge(bytes.fromhex("ca200600cc00cc00"), BASE, BASE, BASE+4)[0], "step")
        self.assertEqual(edge(bytes.fromhex("ca000600cc00cc00"), BASE, BASE, BASE+4)[0], "gap")
        self.assertEqual(edge(bytes.fromhex("da80"), BASE, BASE, BASE)[0], "gap")
        self.assertEqual(edge(bytes.fromhex("ab00cc00cc00"), BASE, BASE, BASE+4)[0], "CALLI")
        self.assertEqual(edge(bytes.fromhex("e2000400cc00"), BASE, BASE, BASE+4)[0], "ambiguous")
        for low in (0x00, 0xfffc):
            self.assertEqual(edge(bytes.fromhex("cc00"), BASE, low, BASE)[0], "gap")

    def test_trace_format(self):
        self.assertEqual(trace_pc(tr(BASE)), BASE)
        for line in ("Trace 0: bad", tr(BASE, cflags=0x200), tr(BASE, cflags=0x202),
                     tr(BASE, cflags=0xa01), tr(BASE+1), tr(BASE, flags=0x200),
                     tr(BASE, flags=0x40), tr(BASE, flags=0x400)):
            self.assertEqual(trace_pc(line), GAP)

    def test_reject_wrong_image(self):
        for image in (b"invalid", bytes(BASE)):
            with self.assertRaises(ValueError):
                verify_image(image)

    def test_no_generic_report(self):
        result = public_result({"model": "private", "frames": ["private"],
                                "early_frame_samples": [{"size": [101, 64], "cc7": "private"}],
                                "error_type": "private", "last_hardware_io": "private"})
        self.assertNotIn("private", json.dumps(result))
        self.assertFalse(result["unchanged_image"])


if __name__ == "__main__":
    unittest.main()
