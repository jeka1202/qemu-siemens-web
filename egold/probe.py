#!/usr/bin/env python3
"""Early E-Gold CPU bring-up, not a completed handset emulator."""
import argparse
import hashlib
import json
from pathlib import Path
from openc166 import sim

MIB = 1024 * 1024
LIMIT = 16 * MIB
PROFILES = {
    "C60": {"chip": "PMB7850", "clock_hz": 52_000_000, "ram_mib": 2},
    "A60": {"chip": "PMB7850", "clock_hz": 52_000_000, "ram_mib": 1},
    "M55": {"chip": "PMB7850", "clock_hz": 52_000_000, "ram_mib": None},
    "MC60": {"chip": "PMB7850", "clock_hz": 52_000_000, "ram_mib": 2},
}

def logical_image(raw: bytes):
    # 14 MiB logical dumps start at 0x200000; 16 MiB captures cover the
    # whole C166 address space. Do not invent missing boot ROM or live RAM.
    if len(raw) == 14 * MIB:
        return b"\xff" * (2 * MIB) + raw, 2 * MIB
    if len(raw) == LIMIT:
        return raw, 0
    raise ValueError("Expected logical 14 or 16 MiB BIN; other flash layouts not yet supported")

def board(model, irom=None):
    p = PROFILES[model]
    # C167 is an instruction-compatible starting point, not a PMB7850 SoC.
    # Read-only CS0 avoids pretending that a mobile NOR device is modelled.
    cfg = {
        "format": "openc166-board", "version": 1,
        "name": model + " E-Gold experimental ROM view",
        "chip": "c167", "clock_hz": p["clock_hz"],
        "chip_selects": {"cs0": {"device": "rom", "image": "$IMAGE",
                                "size": LIMIT, "mask": LIMIT-1}},
        "options": {"bus_timing": False}
    }
    if irom is not None:
        cfg["irom"] = {"image": str(irom.resolve()), "size": irom.stat().st_size}
        cfg["reset"] = {"syscon": "0x0400"}
    return json.dumps(cfg)

class EarlyMemory:
    """Tentative low-memory window. No flash writes or device responses fabricated."""
    def __init__(self, image, cpu):
        self.image = image
        self.cpu = cpu
        self.ram = bytearray(image[:2*MIB])
        self.ram_writes = 0
        self.min_write = LIMIT
        self.max_write = -1
        self.blocked = None
    def read(self, address):
        address &= LIMIT-1
        return self.ram[address] if address < len(self.ram) else self.image[address]
    def write(self, address, value):
        address &= LIMIT-1
        if address < len(self.ram):
            self.ram[address] = value
            self.ram_writes += 1
            self.min_write = min(self.min_write,address)
            self.max_write = max(self.max_write,address)
        else:
            if self.blocked is None:
                self.blocked={"address":hex(address),"pc":hex(self.cpu.pc)}
            self.cpu.request_stop()

def probe(image, model, entry, budget, low_ram=False, freeze_watchdog=False, observe_unmodelled=False, irom=None):
    # This is an explicit entry-point experiment, not a claim of reset boot.
    with sim.Simulator(image, board=board(model,irom)) as cpu:
        bus = EarlyMemory(image,cpu) if low_ram else None
        if bus:
            cpu.attach(0,bus.read,bus.write,peek=bus.read,poke=bus.write)
        expected = irom.read_bytes()[entry:entry+8] if irom and entry < irom.stat().st_size-7 else image[entry:entry+8]
        if cpu.read(entry, 8) != expected:
            return {"entry": hex(entry), "status": "mapping-mismatch"}
        if expected in (b"\xff"*8, b"\x00"*8):
            return {"entry": hex(entry), "status": "empty-entry"}
        cpu.pc = entry
        # Only freeze watchdog for an explicitly labelled diagnostic run.
        cpu.watchdog_frozen = freeze_watchdog
        cpu.stop_on_unmodelled = not observe_unmodelled
        cpu.stop_on_reset = True
        result = cpu.cont(budget)
        return {
            "entry": hex(entry), "status": "flash-write-unmodelled" if bus and bus.blocked else str(result.reason),
            "low_ram_hypothesis": low_ram,
            "watchdog_frozen_for_diagnostics": freeze_watchdog,
            "observe_unmodelled_diagnostic": observe_unmodelled,
            "experimental_irom": bool(irom),
            "ram_writes": bus.ram_writes if bus else 0,
            "ram_write_range": [hex(bus.min_write),hex(bus.max_write)] if bus and bus.ram_writes else None,
            "blocked_flash_write": bus.blocked if bus else None,
            "pc": hex(cpu.pc), "instructions": cpu.instructions,
            "cycles": cpu.cycles, "einit": bool(cpu.einit_done),
            "resets": int(cpu.reset_total),
            "reset_log": [str(x)[:180] for x in cpu.resets[-3:]],
            "unmodelled_count": len(cpu.unmodelled),
            "unmodelled": [str(x)[:250] for x in cpu.unmodelled[:12]],
        }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("flash", type=Path)
    ap.add_argument("--model", choices=PROFILES, required=True)
    ap.add_argument("--entry", type=lambda x:int(x,0), action="append")
    ap.add_argument("--instructions", type=int, default=50000)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--irom", type=Path,help="diagnostic only: external boot ROM, never bundled")
    ap.add_argument("--observe-unmodelled", action="store_true", help="diagnostic only: collect unknown SFR accesses instead of stopping")
    ap.add_argument("--freeze-watchdog", action="store_true",help="diagnostic only: ignore watchdog timeout")
    ap.add_argument("--low-ram", action="store_true", help="experimental writable low 2 MiB bus window")
    args = ap.parse_args()
    if not 1 <= args.instructions <= 30000000:
        ap.error("Instruction limit must be between 1 and 30,000,000")
    if args.flash.stat().st_size not in (14*MIB, LIMIT):
        ap.error("Expected logical raw 14 or 16 MiB image")
    raw = args.flash.read_bytes()
    image, base = logical_image(raw)
    if args.irom and not 8 <= args.irom.stat().st_size <= 65536:
        ap.error('IROM must be 8..65536 bytes')
    entries = args.entry or ([0, 0x200000, 0x800000] if base == 0 else [0x200000, 0x800000])
    if any((e < base and not (args.irom and 0 <= e <= args.irom.stat().st_size-8)) or e > LIMIT-8 or e & 1 for e in entries):
        ap.error("Bad entry address for this image")
    report = {"model":args.model,"soc":PROFILES[args.model]["chip"],
              "image_bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),
              "logical_base":hex(base),"lcd_boot_verified":False,
              "stage":"cpu-bringup","runs":[]}
    for entry in entries:
        report["runs"].append(probe(image,args.model,entry,args.instructions,args.low_ram,args.freeze_watchdog,args.observe_unmodelled,args.irom))
    assert hashlib.sha256(args.flash.read_bytes()).hexdigest() == report["sha256"]
    report["original_unchanged"] = True
    out = json.dumps(report, indent=2)
    print(out)
    if args.report: args.report.write_text(out+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
