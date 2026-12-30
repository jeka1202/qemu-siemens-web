# Experimental Oak DSP instruction engine

**Status:** standalone reference only. It is not integrated into QEMU and is
not a complete OAK78. No genuine DSP mask ROM is included. It cannot currently
change C55 boot behavior; no guest firmware or default QEMU behavior changed.

An independently usable decoder is now implemented in Python, without IDA or
its SDK at runtime. The complete *ordered* 124-entry recognition table and
operand decoding logic are adapted from Hex-Rays' MIT-licensed Atmel OAK DSP
processor module, pinned to commit
[04c0a982](https://github.com/HexRaysSA/ida-sdk/blob/04c0a982c80fd08388e7a3c26ff711fc1c38344d/src/module/oakdsp/ana.cpp).
Its register names and operand decoding order are preserved, rather than
guessing encodings from unrelated Teak cores. See LICENSE.hex-rays.

Primary architecture reference: [Atmel AT75C DSP Subsystem, 1368C–INTAP–08/02](https://dtsheet.com/doc/265568/atmel-at75c),
Table 7 and instruction details; [LSI Logic CWDSP1660 §1.1](https://icbase.com/pdf/LSI/LSI00480106.pdf#page=13)
describes OakDSPCore ISA compatibility. OAK78-specific extensions,
interrupt wiring, reset state, and memory layout remain unverified.

## Components

- `decoder.py`: decodes 16-bit instruction words, optional second words,
  register, memory, immediate, relative branch and special operands,
  subopcode groups and conditions. Nominal cycles are decoder metadata,
  not universal physical cycle timing.
- `core.py`: first executable reference subset (NOP, interrupt-enable flag
  control, page/product-shift field writes, simple MOV with explicitly mapped
  memory, push/pop, direct/relative branches and calls, returns). Extended with four 36-bit accumulators, status flags,
  arithmetic/compare, bitwise operations, conditional accumulator modifiers,
  saturation on data-bus transfers, and previous-product multiply-accumulate.
  See `alu.py`. Separate
  word-addressed program/data buses. No invented ROM contents or guessed DSP
  response; unmapped memory and unsupported operations raise a fault rather
  than silently succeeding. The test initialization is not physical reset.
  Linear and circular address modification (`daau.py`), deferred pointer
  changes, bank exchange, program/data transfers into explicit RAM, and basic
  maskable interrupt entry/RETI at caller-specified interruptible boundaries
  are implemented. Added documented single-word REP and four nested BKREP
  levels with LC/ICR, BREAK, interruptible repeat resumption, and one-level
  manual/automatic A1/B1, page and status shadow switching. Some pipeline
  restrictions are enforced, but non-interruptible pipeline states, actual
  interrupt wiring, and remaining arithmetic/addressing forms are incomplete.
  Documented 36-bit shifts/rotates with shift-mode flag, EXP and NORM,
  single-bit and mask tests, and accumulator-indirect CALLA have been added.
  Logical SHFC is excluded because the reference flag table is ambiguous.
  No device/ROM integration.
- `host_bridge.py`: a separate explicit 512-word dual-port RAM prototype.
  Both host and DSP access the same backing store; the DSP address is a
  caller-chosen parameter, not a claimed PMB7850 register mapping. Tests run
  actual DSP instructions on a synthetic host input rather than synthesizing
  a mailbox completion. Native QEMU integration and hardware wiring are not
  yet present.
- `test_oak.py`: verifies machine encodings against Atmel's reference, all
  65,536 possible first words for safe decoding or rejection, and executes
  a small independent word program through real data/stack/control flow.

Run `python -m unittest discover -v -s egold/oakdsp -p 'test_*.py'` (Python 3.10+).

The flag formula is independently documented in [LSI CWDSP1670, Registers p.96](https://www.icbase.com/pdf/LSI/LSI00490106.pdf#page=96). Arithmetic uses the full 36-bit signed limit and the documented carry/borrow and sticky limit flag; the 32-bit product is consumed before the next multiply result replaces it. The first implementation deliberately excludes speculative peripheral data and unverified special register or pipeline behavior. Address modifier formulas
are from [LSI CWDSP1670 p.50](https://www.icbase.com/pdf/LSI/LSI00490106.pdf#page=50),
verified against the four documented examples. The interrupt vector reference
is Atmel Table 8; it does not establish which physical PMB7850 signal is wired
to each input.

## PMB7850 next requirements

The Siemens A55/C55 [service diagram p.21](https://firmware.center/firmware/Siemens/A55%20%28Piranha%29/Service%20Docs/Manual_L25e_A55_C55_V12.pdf#page=21)
specifies the DSP's distinct program ROM and data ROM, the program/data RAM,
and the 512-word shared memory. Their actual OAK78 program/data address map and
legitimate matching ROM or host-loaded executable remain absent.
Integrate only when a verified CPU/host interface is available; never replace
the real firmware with guessed success or an imitation menu.
