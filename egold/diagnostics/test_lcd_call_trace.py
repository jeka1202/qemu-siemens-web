"""Synthetic-only checks of the bounded LCD call/return observer."""
import json
import unittest

from lcd_call_trace import (BASE, GAP, Page, collect, compare, edge, public_result,
                            scopes, trace_pc, verify_image)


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
    def test_different_outer_same_inner(self):
        image, lines = synthetic()
        pcs, irqs, pages = collect(lines)
        result = compare(pcs, irqs, pages, image)
        for label in ("cd", "first"):
            pairs = result["comparison"][label]["pairs_inside_out"]
            self.assertEqual([p["same_site"] for p in pairs], [True, False])
            self.assertTrue(all(p["same_target"] and p["both_continuous"] for p in pairs))
            for row in result["rasters"]:
                detail = row[label]["first_page_pairs_inside_out"]
                self.assertEqual([p["kind"] for p in detail], ["CALLR", "CALLA"])
                self.assertEqual([p["pages_inside_one_invocation"] for p in detail], [1, 8])
                self.assertEqual([p["same_site_and_target_pages"] for p in detail], [8, 8])
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(str(BASE), json.dumps(result))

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
            pairs, _ = scopes(trace, {2: expected}, pages, code, BASE)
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
