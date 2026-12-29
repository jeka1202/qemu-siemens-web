# E-Gold differential MMIO experiment (0.66)

Scope: observation only. PMB7850 hardware is not DELIC. Infineon's
[PEB20570/20571 datasheet](https://dtsheet.com/doc/201415/infineon-peb20571),
sections 4.9, 4.10, 6 and 11, describes two directions of message exchange:
prepare parameters, deliver a command, mark busy, notify the receiver, clear
busy after handling. This is a library of hypotheses to test, not a register
map or an implementation for the phone. Neither B102 nor a specific interrupt
has been attributed to the DSP on physical hardware.

## Capture and comparison

The experimental C166 debug hook captures the guest PC, QEMU virtual nanoseconds,
physical MMIO address, width in bytes, direction and value at six already observed
candidate register addresses (E806, EF3A, EF3E, F1B2, FFD8, F1D4).
It is off by default. The firmware, register return values and timing configuration
are unchanged. A trace can affect host speed; retain the guest-time key hold.
Virtual nanoseconds are not instruction cycles. There is a 65,536 event limit,
with an explicit truncation marker. No shared RAM, code bytes or flash accesses
are logged by this hook. QEMU CPU-context filter omits debugger/DMA accesses.

For the existing read-only C55 harness, use `--c55-peripheral-trace --mmio-diff`
with the same board/clock/stimulus options as the 0.65 trial. The harness keeps raw
debug only in its temporary directory; publish only the redacted aggregate JSON.
The summary counts consecutive stable reads (polling candidates), per-PC access
sites, changes in candidate control bits and selected pulse edges. It does not
recover the CPU's actual tested masks or assert actual hardware IRQs.
For local diagnostic capture, set `EGOLD_MMIO_TRACE=1` before starting QEMU
with `-d guest_errors -D local-debug.log` and selected I/O debug channels.
Keep raw logs private; they can contain unrelated guest data.

```
python egold/diagnostics/mmio_diff.py local-debug.log --report aggregate.json
python egold/diagnostics/mmio_diff.py local-debug.log --reference physical-normalized.log --report comparison.json
```

A physical collector must independently produce lines with this format:
`egold-mmio ns=0 pc=800000 addr=ef3e width=2 rw=R value=1`.
The example is synthetic, not measured. Normalize clocks relative to boot and
use the exact same firmware/board and stimulus. Matching access sequence uses
PC/address/width/direction and collapses consecutive repeats; no raw comparison
values are exported. It refuses empty or truncated traces. Independent proof
that instrumentation does not perturb a normal phone boot is necessary.

## Next evidence

Capture stock boot before any post-menu event. The first divergent request,
status change and completion interrupt form a focused hardware hypothesis.
Shared memory block traffic, actual tested bit masks, interrupts and microcode
loading require additional instrumented, selective data sources. After a
genuine menu exists, compare one action at a time (audio, volume, network,
shutdown). Do not treat synthetic mailbox tests as phone hardware observations.

## 0.67 correlation follow-up

0.66 captured 1,207 selected CPU events without truncation, including 466 writes at each of the paired F1B2 sites. No captured CPU access to E806/EF3A/EF3E; this is a coverage gap, not proof of no communication. The provisional model still reported 21 accepted/completed operations and seven unsupported events; the original C55 stopped at B102. The [PMB7850 hwdb](https://github.com/siemens-mobile-hacks/hwdb/blob/d8b71eca5df305e46f3f96cd2920fab945311d03/soc/c166/pmb7850.cfg) maps FF9A to IC41, but does not establish a DSP IRQ connection. 0.67 adds FF9A to the trace, counts adjacent pulse pairs and nearby IC41 accesses; the separate model-level callbacks record only masked flags and event classifications. Their source includes debugger access, so they do not establish physical behavior or CPU provenance.
