# PMB7850 targeted register investigation — C55, frozen 0.125

Scope: user-requested differential analysis of F1D4 and FFD8, with experimental switchable hardware models where evidence supports them. No change to original handset firmware, protected/factory data, or stable S-Gold. Private alternate inputs and raw logs stay local. Nothing here establishes a working menu or a proven cause of Wrong Software.

## Observed F1D4 access and static decoded operations

Three distinct C55 fullflash images on exact 0.125: every selected pre-error F1D4 access appeared as a read/write pair at the same actual code location, not isolated reads. The same five immediate operations appear in all, shifted in the older/unversioned candidate. In the public LG1 FW24 reference, the confirmed instructions and source address are:

| PC | Decoded operation | Meaning |
| --- | --- | --- |
| 90B5AE | AND ESFR EA, #FFDF | clear bit 5; RETS |
| 90B5C8 | OR ESFR EA, #0020 | set bit 5; RETS |
| 916F66 | OR ESFR EA, #1000 | set bit 12 |
| 94DAFC | OR ESFR EA, #2000 | set bit 13 |
| 94DCC0 | AND ESFR EA, #DFFF | clear bit 13 |

Decoded using pinned [C166 instruction decoder](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/target/c166/insn.decode) and actual selected-address access sites, not an exhaustive disassembly of arbitrary data. All use the EXTR prefix. The bit-5 routines at 90B59A and 90B5B4 read SCUSLS F0C2, carry out normal SCUSLC F0C0 operations and then update F1D4. Their RMW instructions are immediately followed by RETS; no immediate local branch on the result. Aligned CALLS pattern candidates count four/two and none immediately follows with a conditional branch. Indirect callers and longer flag/dataflow remain unproven. This is not evidence that F1D4 has no effect on later control flow.

[PMB7850 hwdb](https://github.com/siemens-mobile-hacks/hwdb/blob/d8b71eca5df305e46f3f96cd2920fab945311d03/soc/c166/pmb7850.cfg) identifies SCUSLS/SCUSLC, but does not name F1D4. The pinned [QEMU chip mappings](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/soc/chips.c) map F1D4 into SCU on related PMB7870/7880; [SCU register header](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/scu/regs.h) calls offset 1D4 SYSCON3. PMB7850 does not map it. Ordinary synthetic 0.125 qtest confirms F1D4 reads 0 and discards writes. Strong evidence for a missing protected system configuration register, but its PMB7850 functional bit meanings (clocks, DSP or other circuits) remain unknown.

Opt-in proposed candidate [apply_syscon3_candidate.py](../scu/apply_syscon3_candidate.py): stores only observed bits 0x3020, zero reset as an explicit hypothesis, unchanged SCU protection check and state sequence, no invented clock/gate/DSP behavior; PMB7850 mapping not activated by default. Synthetic fixture includes existing physical EINIT protection control and off/on readback. [Dedicated build 52840466413](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52840466413) in progress as of 21:15 UTC. Candidate is not a real silicon model until functionality is established.

## FFD8 and adjacent FFDA: external bus relationship

Both RAM PC 0x1282A and 0x12850 produce only writes to FFD8 in all three C55 images; 18/17 writes before the first raster. The interval before the error raster includes repeated writes from both addresses, never an observed read. On disk, an identical unique paired direct write pattern at offsets 0x400B5E and 0x400B84 (distance 0x26) matches the dynamic PC spacing. The whole short surrounding code window is identical across all images. Aligned direct CALLS candidates to relocated RAM addresses 0x1280C/0x12838 and the coherent instructions support this source-to-RAM location hypothesis; no actual RAM payload dump needed.

The candidate routine uses a selector in R14, writes R13 to FFD8 (or FFDA) immediately before programming BUSCON0 FF0C (or BUSCON1 FF14). A separate routine restores selected BUSCON and clears the corresponding FFD8/FFDA. This links the two unknown addresses to CS-specific external bus configuration rather than evidence of a generic GPIO port. Vendor [PMB7850 product brief](https://radio-hobby.org/uploads/datasheet/11/pmb7/pmb7850.pdf) confirms an external page-mode flash interface, not these register addresses or fields. Working hypothesis: per-chip-select page/timing extensions; no field semantics yet. Qtest on frozen 0.125 with a synthetic image shows both unmapped registers read zero and ignore writes. Since no read was observed, a storage-only latch would not establish timing behavior; do not invent waitstate formulas or hardware state.

## Cross-model comparison

[Static workflow 52840039866](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52840039866) successfully checked the exact previously known hash of each public image. Aligned EXTR followed by short-form matches for clear bit 5, set bit 5, set bit 12, set bit 13, clear bit 13:

| Model / image | Five pattern counts | Paired external bus pattern |
| --- | --- | --- |
| A55 FW09 | 1,1,8,7,5 | 1 |
| C60 FW27 partial archive | 1,1,9,11,7 | 1 |
| MC60 FW10 | 1,1,9,11,7 | 1 |

Static pattern counts are candidates, not confirmed executable sites. C60's archived image lacks the original low region; no reconstruction or modification performed. A55/MC60 dynamic comparison on frozen 0.125 is separate; initial run 52840755065 stopped before execution at PowerShell here-string parsing, corrected workflow commit 953ceac3cd7591763099d8ba41f4117ee4e99dd2. No firmware or private raw report published.

## DSP semantics — separate from F1D4/FFD8

Existing provisional native mailbox implementation [pmb7850_mailbox.c](../mailbox/pmb7850_mailbox.c) is not OAK78 emulation: accepted small command words 1/3/4/8/A/B from C60-derived observations get a 20-us modeled completion. Both new C55 candidates show exactly the same accepted/completed classes before their first raster: 1x01, 2x03, 12x04, 4x08, 1x0A, 1x0B. Seven/six unsupported events are all non-small selector words; no raw larger values exported. It is incorrect to assume these represent seven/six distinct new DSP commands.

The firmware transport surrounding the unsupported events is shared (address shifted between versions): writes 1 to EF3A, generates F1B2 pulse 1 then 0, reads EF3E and loops on bit 0 set. The two pulse instructions and backward branch to the read are confirmed statically at the observed sites. The existing model does not assert BUSY or schedule completion for an unsupported non-small word. It therefore fails to model the actual wait for unsupported requests; that is a specific protocol gap, not evidence of the firmware error's cause or a license to return guessed success. Further isolate whether the unsupported pulse follows a fresh command write or a repeated transport notification of old state, and recover command/payload distinction using only category-level observations and static evidence. No raw values, synthesized protected state or fabricated DSP output.

Status: 0.125 still shows genuine Wrong Software; root cause and menu remain unverified. 


## 21:18 UTC — actual F1D4 candidate outcome and cross-model dynamic

Native F1D4 candidate build succeeded; both synthetic off/on checks passed including the unchanged EINIT write protection. [Build 52840466413](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52840466413) initial screen step failed only at PowerShell here-string parsing before any guest run. [Focused reuse 52841773772](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52841773772) did not recompile: both off and on reproduced known Wrong Software, 1632 accepted bytes, image hash unchanged. Retain optional model, do not present it as the fix; actual bit functions still require investigation.

[Corrected frozen 0.125 cross-model observation 52841428678](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52841428678) completed: A55 FW09 F1D4 2 reads/2 writes, FFD8 19 writes; MC60 FW10 F1D4 2 reads/2 writes, FFD8 7 writes, FFDA 1 write. Both did access this group; neither had LCD accepted bytes in these limited runs. This strengthens the bus-pair hypothesis, but code paths and board models differ. No new C60 partial-image reconstruction.

User requested continuing actual implementation, not repeated proof-only tests. Two independent experimental model changes:
- [EBU extension candidate](../hardware/apply_ebu_extension_candidate.py): disabled by default, independent FFD8/FFDA CS0/CS1 state latches, zero reset/readback hypotheses, no guessed wait-state formula or altered mapping.
- [Mailbox transport BUSY candidate](../mailbox/apply_transport_busy_candidate.py): disabled by default; for an unsupported request, tests a short BUSY interval using the existing experimental latency, then clears BUSY without setting command done, changing command, or creating DSP payload. Separates waiting for transport availability from processing the actual DSP command. This is not a verified physical latency or DSP command implementation. Safe event-only logging option additionally separates observations from raw MMIO logging.
- [Focused build workflow](../../.github/workflows/egold-io-candidates.yml) compiles both plus the earlier optional F1D4 state and compares real C55 with independent flags (default off, EBU only, DSP only). Synthetic test checks unchanged known-command behavior, no completion for unknown command, EBU states and BUSCON independence. Working menu remains the acceptance goal. 


## 21:42 UTC — independent IO candidates completed

[Corrected native build 52843983795](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52843983795) compiled both changes. EBU register-window descriptors were added after an initial missing-table assertion. Synthetic firmware-free testing switched from unbounded wall-clock CPU execution to bounded NOP intervals, and then independent fresh machines rather than continuing the same test machine twice. [Verified artifact reuse 52845457507](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52845457507) passed all five independent synthetic instances and the actual C55 observation. Known small commands behave identically; unknown transport can assert BUSY and return idle without setting completion or altering the synthetic command. FFD8/FFDA are independent latches, BUSCON unchanged. Actual C55 control/off, EBU-only and DSP-only all show exactly the known Wrong Software framebuffer, 1632 accepted LCD bytes in each. Input unchanged; no menu. These hypotheses did not solve the early firmware failure. Keep opt-in; do not fabricate DSP responses.

Next [transport event classifier](../mailbox/transport_events.py), via an existing binary and a single public C55 observation, separates fresh command-register-write generations from repeated notifications. It observes only model-event offsets and handshake bit categories, not raw command values or payloads. This is groundwork for a functional DSP transport implementation rather than another native timing-only trial.

## 21:49 UTC — DSP write generations and shared-memory transport

[Event-only run 52845991667](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52845991667) passed. Before the first raster there were 37 command-word writes, 21 accepted requests, 21 completions and seven unsupported requests. All 28 notifications followed a fresh command-word write generation, none was a repeat of a prior generation. After the seven unsupported notifications the observed reads were seven status reads (BUSY=0, DONE=0), no command read in that generation. The provisional model has neither the actual semantic response nor OAK78 execution; this does not identify the cause of Wrong Software. Frame and original input unchanged. Do not implement a repeat-pulse suppression as a solution.

A new specific discrepancy in the implementation: [upstream PMB7850 chip definition](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/soc/chips.c) places the 1 KiB XBUS RAM at E800. [soc.c](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/soc/soc.c) models byte writes into that word-wide RAM as replicated to both byte lanes, whereas the added E806 command overlay uses [normal register semantics](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/mod.c), preserving the other byte. The hardware meaning of E806 as an ordinary shared-memory word is a hypothesis; the software inconsistency is definite. [Independent candidate](../mailbox/apply_shared_command_byte.py) adds optional byte replication only at E806, leaves normal 16-bit command writes and all other registers unchanged and records only the category (byte store, not its value). [Fixture](test_shared_command_byte.py) compares both byte lanes against the adjacent ordinary XBUS memory, then original C55 off/on in the [separate workflow](../../.github/workflows/egold-shared-command.yml). No firmware edit or new guessed response. Outcome pending.

An additional processor reference is the LSI Logic [CWDSP1660 manual, section 1.1](https://icbase.com/pdf/LSI/LSI00480106.pdf#page=13), which states compatibility with the OakDSPCore instruction set, with encoding tables in section 5. It complements the previously identified CWDSP1640 manual; it is not a PMB7850/OAK78 physical mailbox reference or mask-ROM image.

## 21:56 UTC — byte-lane candidate result

[Build and original boot comparison 52846944164](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52846944164): Windows native build passed; both firmware-free byte-lane fixtures passed, including ordinary E808 replication, existing E806 partial-store behavior off, E806 replication on, aligned word and independent neighbor. Both actual C55 modes reproduce the identical error frame, 1632 accepted LCD bytes, same 37 command writes and seven unsupported requests, unchanged input. The new command-byte-write category was absent before and between the two raster onsets in both runs; event log was not truncated. Thus the candidate fixes a specific simulated memory-semantic discrepancy but is not relevant to these observed early C55 writes. Keep optional, do not present it as a boot fix. No reason to repeat.

The [A55/C55 service block diagram p.21](https://firmware.center/firmware/Siemens/A55%20%28Piranha%29/Service%20Docs/Manual_L25e_A55_C55_V12.pdf#page=21) distinguishes the MCU's 1K-word dual-port RAM and the separate DSP shared 512-word memory, and documents OAK78's 60K-word program ROM/36K-word data ROM. It does not specify the mailbox addresses or responses. Current 1 KiB XBUS RAM size is consistent with the DSP shared block, but that is not a verified address assignment or evidence of protocol implementation. Original DSP ROM and matching physical inputs have not been obtained. Avoid unsupported command-completion or factory-data substitutions.

## 22:03 UTC — independent executable Oak DSP instruction engine

Found the official MIT-licensed [Hex-Rays Oak DSP decoder](https://github.com/HexRaysSA/ida-sdk/blob/04c0a982c80fd08388e7a3c26ff711fc1c38344d/src/module/oakdsp/ana.cpp), pinned source plus register/operand helpers. A new standalone [egold/oakdsp module](../oakdsp/README.md) ports 124 ordered opcode recognition patterns and callback-derived structured operands; copyright/license preserved. It does not require IDA. The first independent executor handles a documented subset (simple word moves, mapped memory, stack, condition/control, page, product-shift field, interrupt enable bit). It faults on absent memory or unsupported operations rather than returning success. [Windows and Linux CI 52848976683](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52848976683) both passed: six tests each; 59,146 recognized first-word patterns (55,701 one-word, 3,445 two-word), 6,390 unrecognized; these are encoding counts, not an instruction-coverage percentage. Executed the independent synthetic 11-word program through real instruction fetch, memory movement, subroutine, stack and interrupt-enable bits, nine executed instructions, correct 14 nominal cycles. No original OAK78 mask ROM, no PMB7850 hardware integration, no change to the C55 screen. This is a reusable execution foothold, not a fabricated boot or fully validated CPU.
