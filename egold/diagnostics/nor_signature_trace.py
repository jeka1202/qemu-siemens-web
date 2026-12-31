#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Fixed projection of signature command windows for the C55 experiment."""
import re


class SignatureTrace:
    _start = re.compile(r"egold-nor-sig ns=([0-9]{1,19}) wide=([01]) declared=([01]) phase=([012])")
    _read = re.compile(r"egold-nor-sig-read category=([0-8])")
    _sources = ("cpu_command_vendor", "cpu_command_device", "cpu_command_other",
                "cpu_array_vendor_slot", "cpu_array_device_slot", "cpu_array_other",
                "cpu_romd", "vendor_responder", "device_responder")

    def __init__(self):
        self.windows = []

    def observe(self, line):
        if not line.startswith("egold-nor-sig"):
            return
        line = line.rstrip("\r\n")
        start = self._start.fullmatch(line)
        if start:
            if len(self.windows) == 16:
                raise ValueError("signature event bound exceeded")
            ns, wide, declared, phase = map(int, start.groups())
            self.windows.append((ns, bool(wide), bool(declared), phase, set()))
            return
        read = self._read.fullmatch(line)
        if not self.windows or not read:
            raise ValueError("invalid signature observation")
        self.windows[-1][4].add(self._sources[int(read[1])])

    def summary(self, setup_ns=None, complete_ns=None, edges=()):
        result = []
        for ns, wide, declared, phase, observations in self.windows:
            result.append({
                "wide": wide, "declared": declared,
                "phase": ("pre_submit", "busy", "post_complete")[phase],
                "before_setup": ns < setup_ns if setup_ns is not None else None,
                "sources": sorted(observations),
            })
        return {"windows": result, "at_limit": len(result) == 16,
                "first_complete_to_last_edge_ns": (edges[-1][0] - complete_ns
                                                    if edges and complete_ns is not None else None)}
