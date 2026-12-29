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

## 0.67 result and 0.68 provenance follow-up

The 0.67 capture contains 5,208 CPU events and 2,043 model callbacks. 466 adjacent F1B2 pairs at 9775DA/9775DE have bit 0 clear in both writes, so naming them bit-0 DSP request pulses would be incorrect. There were 37 earlier bit-0 high/low pairs at three other sites. The model's seven unsupported events precede the FF80 startup code; all 21 provisional completions occur by 399 ms. IC41 has 1,999 register writes with enable and pending set but only two reads where pending is seen. This is consistent with a possible software-triggered interrupt/PEC service, not proof. C55 B102 remains at ~2.629 s, six uniform frames. 0.68 records selected F1B2 low-nibble changes and actual emulated IC41 service callbacks (CPU acknowledge, PEC transfer, GPIO high, selected software-register request) without altering routing. At three already observed access PCs, QEMU's translator records an opcode-category and encoded bit-mask where applicable, paired with a same-PC observed MMIO access; translation count is not execution count. No program bytes, data payload or branch targets. The result remains a model diagnostic, not a physical trace.

## 0.68 result and 0.69 route observation

0.68 confirms bit 3 (low nibble 8→0) at the 466 F1B2 pairs; both selected sites are MOV immediate-to-register category. At the IC41 RMW site the translated category is BSET, encoded mask 0x80; 1,997 actual emulated acknowledgement callbacks, no GPIO high or PEC callback captured. The firmware still reaches B102. This distinguishes the observed software request from externally asserted IRQs without claiming their physical cause.

0.69 adds a bounded MemoryRegion routing diagnostic specifically for pmb7850-mailbox: absolute memory-region address, device-relative offset, access width/direction, whether the wrapper could resolve CPU context and whether transaction attributes were unspecified. No value, guest bytes or payload. This investigates why E806/EF3A/EF3E are absent from the selected CPU capture despite model callbacks. An absent context is not automatically debugger-originated. Do not compare these route records as CPU observations until provenance is established.

## 0.69 result and 0.70 label correction

1,994 mailbox MemoryRegion transactions all have resolved CPU context (attrs specified). XBUS parent-region debug addresses are 0x06 (offset 0, 58 transactions), 0x3a (offset 2, 37 W), 0x3e (offset 4, 891 R), whereas F1B2 offset 6 is already reported absolute. Thus previous absence of E806/EF3A/EF3E in the CPU-only capture was an address-labeling gap, not a lack of CPU access. 0.70 normalizes exactly those observed tuples to the already configured E806/EF3A/EF3E addresses only for the opted-in debug wrapper. Raw route labels remain separately available; no underlying memory-region remapping or device behavior change. The new run must show all three formerly missing register groups and no truncation. B102 is still unlocalized.

0.70 normalized the label passed to the downstream debug function but the expected CPU series remained absent (CI assertion E806 missing). 0.71 emits the private selected 16-bit operation directly at the MemoryRegion wrapper, only when the verified tuple and resolved CPU context match. The normal route labels remain unchanged and the same parser consumes the record. This is solely observation; B102 and authentic menu remain unresolved.

## 0.71 direct capture result

The MemoryRegion hook fixes the missing coverage: 6,194 selected CPU accesses (986 additional), including the full 21/37 E806 reads/writes, 37 EF3A writes, and 891 EF3E reads. The independent mapped-route counts match. There are 37 candidate request rising edges and 3 EF3E polling sites; a maximum of 43 stable consecutive reads. B102 remains around 2.629 s, six uniform frames. This is now suitable for comparing an independently measured physical trace, which is still absent. Use new transaction-window aggregate to separate accepted/unsupported/unclassified provisional model requests, record observed busy/clear/completion bit reads before next command, and classify late callbacks as ambiguous. No raw command value or payload is exported.

## Request-window result and XBUS RAM observation

Exact 0.71 artifact rerun: 37 bit-0 request windows, 21 accepted/completed (all show busy then clear, 18 with completion-bit read), 7 unsupported and 9 no-callback (4 completion-bit-set, 5 zero). All 16 unaccepted windows show one busy-clear read and no E806 read. No ambiguous model callback. Model clear is read 20.153–20.231 us after accepted requests, a property of the provisional 20 us model, not a measured physical delay. B102 occurs much later, so no direct stall in these early selected request windows was observed. Unverified indirect effects remain possible.

0.72 logs only XBUS RAM callback write offset, width and virtual nanoseconds on the 1 KiB upstream model at E800. The hwdb labels this region unknown; the size matches the service-manual DSP buffer but physical mapping is not proven. Correlate callback counts between observed F1B2 bit-3 pulses and within 100 us before them. Payload and arbitrary memory are never logged. Direct reads and other paths are not observed; zero callbacks do not prove no CPU access. No device behavior changes.

## 0.72 XBUS RAM result

Windows artifact build succeeded (run 52513260021); observation assertions passed, the legacy location-dependent interrupt-controller fixture still failed. Original C55 reaches B102 at 2.6286 s with six uniform 101×64 frames. The opted-in XBUS RAM callback records 6,203 writes, 510 distinct word offsets, no truncation; 3,971 writes before the first bit-3 pulse, one after the last. Between bit-3 pulses 447 of 465 intervals have writes (2,231 total). Within 100 us before 446 of 466 pulses, 1,784 writes occur. Offsets 0xA4 (456), 0xAE, 0xB0, 0xB2, 0xB4 (454 each) dominate. This is a concrete temporal association in the emulator, not a confirmed DSP memory map. The first/last rising edges at virtual 402.408/2628.231 ms imply mean separation about 4.79 ms; that alone does not establish GSM timing. An exact artifact rerun groups ordered preceding offset/width sequences in nonoverlapping windows, including lead time from last write; no payload or device behavior change. Next determine pulse interval distribution and actual CPU read path, only where evidence warrants.

## Repeated signature and 0.73 CPU data path

Exact 0.72 artifact rerun (52515942664): 11 parser tests passed, same 6,203 callbacks, 466 bit-3 pulses and B102. Exactly two disjoint preceding-100-us signatures: 446 pulses with four 16-bit writes in descending offsets B4, B2, B0, AE, and 20 with none. The final write precedes the pulse by 13.076–81.999 us in virtual time. Payload is not captured; a control/data protocol and DSP hardware identity are still hypotheses.

Upstream C166 CPU maps data addresses via identity-mask TLB, and its XBUS RAM is a ROM-device (direct reads need not invoke the write callback). 0.73 adds an independent opt-in, bounded post-access trace in the ordinary translated load_data/store_data path, checking both the E800–EBFF address range and actual MemoryRegion identity. The trace emits virtual time, offset, width and direction, but not values or a stale env PC; odd-word helpers and other bus masters are not included. Only enabled in the vCPU-timer MMIO test. Compare write coverage to actual device callback, summarize read offset frequencies and before/after-pulse windows, and pulse interval distribution. No emulated responses or register values changed.

## 0.73 CPU data observation

Native Windows 0.73 build passed (52516478181), new diagnostic coverage passed; only the pre-existing ITC placement-dependent smoke failure remains. The ordinary translated CPU data hook records 7,987 accesses: 6,203 writes, matching total model callbacks, and 1,784 reads. The four word offsets B4/B2/B0/AE each have exactly 446 reads; all 1,784 reads occur in the preceding 100 us of 446/466 bit-3 pulses, and none in the following 100 us. The model remains static XBUS RAM, not a physical DSP capture. Exact CPU read/write interleaving still needs to be classified. Pulse intervals: 465 samples, min 4.613167 ms, median 4.779305 ms, max 4.897925 ms; 442 round to 4.8 ms, 18 to 4.6 ms, 5 to 4.9 ms. Timing alone cannot identify a hardware function. Original C55 still B102 at 2.628533 s, six uniform frames. Exact artifact follow-up groups combined CPU R/W ordered signatures, adjacent same-offset read/write timing and cross-checks per-offset CPU writes with device callbacks. It also groups existing selected hardware marker counts of IC32/IC34/IC42 by PC and boot status, because these dominate aggregate reads (418,567/333,023/14,230). The hwdb identifies IC34 as a GPT route and IC42 as an ASC0 route, not proof of their cause. No new device response or firmware change.

## Exact 0.73 sequence and 0.74 failure path snapshot

Exact 0.73 rerun 52519331852 passed all 13 parser checks. CPU write counts by offset/width match model callback counts, not just the total. Each of 446 nonempty pulse windows contains identical adjacent read/write pairs in order B4,B2,B0,AE (1,784 pairs; read→write separation 461–770 ns). 20 empty windows. No observed immediate post-pulse RAM reads, so this is not evidence of a conventional request followed by an immediate readback. The large interrupt-register reads do not locate the failure: 418,622 IC32 reads at 94A134 occur only **after** B102; 166,450 + 166,524 IC34 reads at 00034A occur before and in 0001; IC42 bulk reads occur after B102. In FF80 phase only a few writes/reads of IC34/42, no massive wait. They are phase-classified selected hardware markers, not full instruction traces. Prior 0.47 physical GPT phase fix remains intact.

0.74 adds opt-in recent executed translation-block entry history, a bounded 128-entry ring with adjacent duplicate compression. Snapshots at the previously observed CC7 write PC DC9E6C only (max eight), correlated with the actual B102 marker within 100 us. No guest instructions, arbitrary memory, operands or stack contents, no replay, no debugger PC changes. Public aggregate reports completeness and up to 16 final block entries, not a full call stack or precise conditional branch. Diagnostic only under native vCPU clock and the explicit MMIO test. This targets the actual failure path instead of speculating about responses.

0.74 (52519784043) built successfully. The original C55 with path diagnostic activated reaches FF80 and reproduces all 466 bit-3 pulses and 6,203 W/1,784 R XBUS accesses, then the connection is reset at ~2.628 s virtual, before the previously measured CC7 B102 write. No snapshot header or B102 marker, five uniform frames. Source image unchanged, no observed menu, and no evidence of successful boot. This is a diagnostic failure, not resolution of B102. The older ITC fixture also fails as before. The isolated exact-artifact A/B run 52522583334 uses the same binary/image, while the new harness explicitly toggles the path flag and reports only host process exit code and categorized stderr (no raw stderr or memory). Await both results before any implementation fix.

### Controlled 0.74 result and 0.75 observation-only repair

The [exact 0.74 A/B](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52522583334) ran both modes and 14 parser tests. Trace off: original B102 at 2.628567 s, six uniform frames. Trace on: same repeated XBUS operations, connection reset before B102, no snapshot, five frames. Both host stderr files 20 bytes, no classified fatal, process exit was not yet available at first poll. This establishes an instrumentation-specific regression, not the cause of B102. Found a concrete source-level mistake: pinned [generic translator](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/39bbb06f377ff44260f2769f627496239165f66e/accel/tcg/translator.c) sets db->insn_start to tcg_last_op() after calling the target's insn_start hook. 0.74 emitted the snapshot helper after the required instruction marker, so the generic framework records the wrong TCG op and C166 mutates it as an instruction marker. 0.75 removes that emission from insn_start and uses the ordinary env-ABI helper only after the known B102 word store to FE8E has returned. The actual CC7 marker at the previously observed PC is still independently required; no guessed PC is called an observation. Final 16 block entries, no guest memory/state. An explicit --b102-path toggle and brief natural-exit grace distinguish the diagnostic from normal boot. [0.75 native build](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52523051772) pending. The alternate public QEMU HMP exec/nochain mode can be used late in the run if the custom hook still fails, without a guest modification or new vendor data. User reaffirmed continuing at 09:40 local.

### 0.75 restores the B102 observation (29 December, 12:59 UTC)

[Native Windows run 52523051772](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52523051772) compiled; the new path assertion passed, legacy ITC fixture still fails. With explicit path trace active, unchanged C55 once again reaches actual B102 at 2.628572802 s, six uniform frames, 6,203 W/1,784 R XBUS; host exit code 0 after the firmware shutdown (harness socket reset). One complete snapshot linked at exactly the same virtual timestamp as the public CC7 marker; 16 distinct executed TB entries, ending 91F506 → 977B1C/1E/2A/2E → 91F55A → DC91C4 → DC9376 → DC938A → DC9E62 → DC9E66 → DC9E6C. Entries are observations of execution, not a call stack, branch types or guest code bytes. The previous trace-only failure is removed. Authentic menu still absent and cause of B102 not established.

0.76 augments only those 16 known TB starts with capped translation metadata: selected branch/call/return opcode category, direct exit candidate plus slot (0/1), or indirect exit candidate with no target value. Associate only with consecutive actual TB entries in the independent B102 snapshot; multiple variants and unknown/indirect routes stay explicitly ambiguous. A matching direct candidate is not a retired branch trace or absence of intervening IRQ. No branch forcing, data/condition values, firmware modification or invented DSP behavior. New native CI pending.

### 0.76 selected control-flow associations (29 December, 13:19 UTC)

[Native Windows 0.76 run](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52526159737) built successfully; the selected metadata assertion passed and only the known ITC physical fixture failed. Unchanged C55 once again reaches B102 at 2.628576263 s, six uniform 101×64 samples, host exit 0. Same 16-block history at the exact marker timestamp. 29 distinct translated exit candidates and 12 decoder sites, no truncation. Among the 15 consecutive executed TB pairs: eight unique direct matches, three indirect candidates, four unclassified. Specifically, 91EF90/98/A0 JMPR slot1, 91EFB8 JMPA slot0, 91F512 RETS candidate; 91F55A RETS candidate; DC91D6 JMPA slot0; DC9386 JMPA slot1; DC9396 JMPI candidate; DC9E64/6A JMPR slot1. This is a decoder association, not proof of a dispatch table, actual branch condition or cause of B102.

0.77 adds only selected actual exit metadata, emitted in the chosen TCG path after the branch condition (direct slot0/1, validated indirect slot2, or normal DISAS_UPDATE/EXIT slots3/4). The 128-entry internal ring carries a monotonically increasing TB entry serial; only last 32 selected exit records are emitted at the actual CC7 B102 snapshot. The analyzer matches the exact serial and the next executed entry, retaining missing/mismatched/ambiguous cases. Decoder condition selectors are ISA metadata, not guest flag values or arbitrary data. No branch forcing or register/clock/firmware changes. This is still diagnostic, not an emulator boot fix.

### 0.77 actual selected exits (29 December, 13:39 UTC)

[Native Windows 0.77 run](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52529610987) built successfully; the new path assertions passed and only the existing physical ITC fixture failed. Original C55 hash unchanged, B102 at 2.628536571 s, six uniform 101×64 frames, host exit 0. Fourteen of fifteen adjacent TB entries match their actual selected exit and exact serial. Three JMPR NZ branches at 91EF90/98/A0 select fall-through; JMPA NC at 91EFB8 selects its target. 91F512 and 91F55A are actual RETS exits. 977B1C/28/2A use normal DISAS_UPDATE, not observed branches; 977B2E remains missing. DC91D6 JMPA NZ takes its target, DC9386 JMPA UGT falls through, DC9396 JMPI UC actually reaches DC9E62; DC9E64 JMPR Z and DC9E6A JMPR NZ fall through. This narrows the actual path but does not establish a dispatch table, hardware cause, or a boot fix.

0.78 records last executed Z and C setter sites (ordinary lazy-flag writes only; reset at every actual TB entry) via an opt-in bounded ring linked to the exact 0.77 exit serial. The writer PC is paired with capped decoder category/ALU operation metadata, never operands, flag values or memory. Deferred PSW writes and helper-only flag updates are not captured, and missing/ambiguous or inherited sources remain unknown. A translated candidate is interpreted as a conditional branch only with its matching decoder kind. No changes to guest code, peripheral responses, or timing. Native CI pending.

### 0.78 flag-writer diagnostic correction (29 December, 13:59 UTC)

[Native Windows 0.78 run](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52533254219) built successfully with 38 selected translated setter sites. Original C55 hash unchanged, B102 at 2.628610062 s, six uniform 101×64 frames, host exit 0, legacy ITC physical fixture failure only. All 14 serial-linked exit records showed zero Z/C setter sites. Source audit revealed the ring allocated and printed the new fields but **did not copy the current observed Z/C setter PC into the record**. This is a diagnostic bookkeeping error, not evidence that the firmware did not update flags. 0.79 copies both fields before advancing the ring (commit 464f729a) and requires at least one nonzero/decoded runtime writer site in this selected baseline before treating the observation as usable. No new firmware or hardware behavior. 

### 0.79 and independent ITC layout check (29 December, 14:19 UTC)

[Native Windows 0.79](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52536326786) built successfully, corrected diagnostic check passed; legacy ITC fixture failure remains. Original C55 unchanged, B102 virtual 2.628566971 s, six uniform 101×64 frames, exit 0. All eight conditional branches in the selected path have their actual same-TB CMP writer: 91EF8E/96/9E and DC91D4/DC9E62 register-immediate short; 91EFB4 direct memory/short-register CMP; DC9382/DC9E66 short-register/immediate. This establishes the operation categories, not the compared values, source of the register values, or cause of B102. 0.80 adds only operand source class at those eight sites (general register or short SFR; immediate, internal RAM address, actual XBUS RAM region, selected public MMIO address, or other memory address), paired to the actual matching CMP flag writer and exit serial. No values, register indices, actual data addresses, or additional memory reads; last 64 compressed TB entries for bounded antecedent context.

[Exact 0.78 ITC marker-page comparison](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52536608041), 42 synthetic cases: direct F800/F900 passes all 7 with either FD00 or F700 markers. Mirrored F300/F400 and direct backing FB00/FC00 each fail the same two comparisons with either marker address: first handler PSW marker retains 0xBEEF, first handler SP marker retains 0xBEEF in nesting priority6, while entry counts and second handler status remain expected. Moving data to a different page does not fix it, so same-page marker writes are not supported as explanation. Next [synthetic placement matrix](https://github.com/jeka1202/qemu-siemens-web/actions) varies main location independently of handler location, plus FC00 alignment offsets, on the unchanged exact artifact. No physical phone or firmware used, no change to CPU behavior.

[Independent synthetic placement matrix](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52540078031), 27 cases: F900 handler passes with either F800 or FB00 main; FC00 fails the same two comparisons with either main. Moving handler to FC02/FC04 gives different wrong first-handler PSW/SP markers; FC08 misses the initial entry marker; FC10/FC20 pass all three cases. This is consistent with the reset CP=FC00 bank overlapping test code. Pinned C166 source sets old-bank flags on debugger CP write, and the first real instruction uses old bank. The fixture's first MOV R4,#0 can overwrite the synthetic handler word at FC08. This would explain every tested offset, but actual code readback is required. Separate CP delay A/B adds two initial NOPs before GPR access and compares only the fixture-generated handler words before/after; no emulator behavior altered. Do not claim an ITC defect if this is a synthetic fixture overlap.

### Additional archive target (29 December, 14:35 UTC)

- [Lauterbach C166CBC debugger manual, p. 16](https://www2.lauterbach.com/pdf/debugger_166cbc.pdf#page=16): exact E-Gold PRACTICE script path: `~~/demo/c166/etc/egold/demo.cmm`. The manual refers to it in the ICD-166CBC preparation mode. [Page 14](https://www2.lauterbach.com/pdf/debugger_166cbc.pdf#page=14) explicitly lists PMB7850. This establishes a specific artifact worth seeking; no script or peripheral map has been retrieved.
- Earlier official public TRACE32 ZIP inventory ([run 52508024071](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52508024071)) already searched for egold and PMB model names in all 41 sim166.zip and 242 mon166.zip entries: no matching E-Gold path. The 43 generic mon166 peripheral definition files have no selected MMIO address matches ([run 52508368470](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52508368470)). No reason to redownload these same packages.
- [Lauterbach p. 26](https://www2.lauterbach.com/pdf/debugger_166cbc.pdf#page=26) notes that DPEC accesses reduce CPU execution speed and an old PMB7850 JTAG connection could inhibit idle mode. Keep debugger-assisted timing separate from untouched hardware boot. Full TRACE32 distributions need authorized access; neither the public manual nor the ZIP inventory establishes SDK availability.

### 0.80 and verified fixture correction (29 December, 14:39 UTC)

[Native Windows 0.80](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52540433190) built successfully; all eight source-category associations verified. Seven comparisons are general register/immediate; only 91EFB4 is general register/other memory address (not an identified XBUS RAM or selected MMIO address). No arbitrary data addresses or values recorded. C55 unchanged, B102 2.628546194 s, six uniform frames. The longer 64-TB path contains the previously observed software-IC41 site 973FCC, then 0xA4 (the native vector41 at scale 0), 977AF6, and the already known 91EF8A...B102 sequence. Last model IC41 acknowledgement is 7,615 ns before B102 in this run. This supports a targeted differential comparison of prior IC41 vector paths; it does not establish the physical DSP cause. 0.81 stores only four most recent vector-window prefixes (48 compressed TB entries each) and compares the final linked B102 prefix to earlier ones only when exact serial and unique nearby acknowledgement agree. No replay or forcing of hardware responses.

[Exact 0.78 CP pipeline A/B](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52540685198) verified the fixture error: in all six undrained cases using FC00/FC08 handlers the synthetic word at FC08 was overwritten by zero. With two NOPs after debugger CP change, all six retained code and passed their interrupt checks; FC10 control remained intact. The F900 control's nested stack overlaps one synthetic code word at F954 in both variants, so it is not a clean structural control. Fixture correction 05bf5bae drains two instructions, checks all programmed handler words unchanged, moves direct layout to FA80 outside the physical stack window, and retains an opt-in no-drain test. An exact 0.80 six-layout seven-case rerun is underway; no CPU behavior changed. These were fixture artifacts, not evidence of a PMB7850 interrupt-controller defect. Real original B102 remains open.

[Corrected exact 0.80 ITC regression](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52543703861) completed: 6 layouts × 7 cases = 42/42 passes, every synthetic handler word unchanged, both marker addresses. The old ITC failure is resolved as a fixture issue, with no emulator hardware behavior change. Native 0.81 full regression pending.

### 0.81 differential vector prefix result (29 December, 14:59 UTC)

[Native Windows 0.81](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52543988956) compiled and the complete smoke workflow passed, including corrected seven-case default ITC fixture. Exact separate corrected 0.80 matrix was 42/42. Original unchanged C55 still B102 at 2.628570924 s, six uniform frames, exit 0. 1,997 actual 0xA4 TB starts, bounded latest four windows retained. Final 25 entries exactly linked to 64-TB suffix and unique nearby model ACK, 7,615 ns before B102. Closest prior ACK-linked window and final share nine TB entries with equal repeat counts, then diverge 91EFD0 vs 91EF8A, immediately following 91EF82. Second previous ACK-linked window shares 18 entries, then diverges 91F52C vs 91F55A immediately after 977B2E. Third previous window shares 19 but is not uniquely ACK-linked, so do not infer cause. 977B2E may be an interrupt return, and differences in restored return PC may be expected; not proof of a failed handler. 

0.82 adds selected actual exits at 91EF82, 977B2E and 91F55A within each retained vector prefix, matching source serial and observed next TB; adds a separate post-helper RETI slot5 (return from interrupt restores PC in pinned C166 helper). No branch or return modification. Capture last same-TB lazy Z/C writer category at 91EF82, with no guest values or arbitrary addresses; compare final and earlier distinct ACK-linked windows. Goal is to distinguish real pre-return decision from ordinary interrupt return to different caller. 


### 0.82–0.83: IC41 entry and return-frame check

Windows 0.82 build/smoke passed (run 52547546447). The actual 91ef88 JMPR NZ follows CMP 91ef86: prior 1 took 91efd0, final/prior 2/prior 3 fell through to 91ef8a. Actual RETI at 977b34 returned to 91f52c (prior 2), 91f55a (final and prior 3). Actual RETS at 91f55a then returned to dc91c4 (final) or 92309c (prior 3, ambiguous ACK). This does not demonstrate a bad return; interrupted tasks may differ. B102 and six uniform frames unchanged.

0.83 observes IC41 CPU service entry, pairs by nesting depth with successful RETI, compares only equality of normalized saved return PC, SP, CP and popped saved PSW, with two previously observed return PC classes. The diagnostic does not change context or control flow, does not export frame contents, and excludes PEC/traps from IC41 entry classification. The parser links a completed context record to a unique nearby ACK in both directions, counts equality groups before B102 and summarizes last four ACKs. A mismatch can represent intentional task switching, not necessarily corruption. Run result pending.


0.83 verified: run 52551301951 build and smoke succeeded. All 1,996 completed IC41 RETI observations before B102 matched normalized expected PC, SP, CP and saved PSW. Last unique ACK-to-marker 7,615 ns, RETI-to-marker 2,153 ns, entry/return class 91f55a. Other unique ACK returns 91f52c, also all equal. Two other recent ACKs are ambiguous/unpaired, not failures. C55 unchanged, B102 at 2,628,613,171 virtual ns with six uniform frames. No demonstrated interrupt-context corruption. The differing far return after RETI is a separate mechanism.

0.84 limits the extra actual exit annotations to 13 previously observed caller TBs preceding the final IC41 vector (dc9152, dc915e, 86b202, dc9166, dc91c0, 86b06c, 91f53a, 91f548, 973fcc/ce, 91f554/556/558). Caller associations are exact TB serial and executed exit matches, distinct from last 16 TBs. Any asynchronous vector boundary is explicitly labelled, not treated as a regular branch mismatch. This is intended to test the concrete far-call and resumed caller relationship, not infer a full stack or diagnose unsupported hardware from an error code. Results pending.


0.84 run 52554933652 built; smoke failed only at the selected control-flow metadata truncation guard. Actual unchanged C55 boot report B102 at 2,628,572,555 virtual ns, six uniform frames, all 1996 observed IC41 frames equal. 12/13 selected caller exits match; 91f558 selected 91f55a before actual A4 asynchronous vector entry. CALLS dc9162→86b0be, RETS 86b204→dc9166; CALLS dc91c0→86b06c, JMPS→91f53a; CALLS 91f550→973fcc, BSET IC41 and RETS 973fce→91f554. RETI 977b34→91f55a, then RETS 91f55a→dc91c4. Branches dc9168 CMP and dc91d4 CMP after respective returns; not yet evidence of their operand's origin. Repeated translation metadata exceeded the previous count cap, not a new guest failure.

0.85 exact duplicate translation rows are suppressed while runtime helper generation continues unchanged; cap 4096 unique rows. Bounded GPR backing-byte map starts at actual dc9152 TB and tracks only translated store_gpr/store_gpr_sized, phases before first call/first call/between calls/second call/IRQ/after RETI/resumed caller. Comparison dc9168 and dc91d4 uses actual write-bank pointer and operand byte range without reading/logging values or exposing internal pointers. Reports writer only if all operand bytes share one observed store, serial-linked to the two selected TBs and not truncated. Direct memory aliases, PEC and direct helper writes are outside coverage. No assertion that latest observed store is full-memory last writer. Results pending.


0.85 verified run 52558991387 build and smoke succeeded, no metadata truncation. C55 unchanged B102 2,628,611,716 virtual ns, six uniform frames. Exact linked caller window 38 actual ordinary translated GPR stores, both observed 16-bit CMPs dc9168 and dc91d4 have last observed full backing-byte write at dc9166 (between far calls). No evidence that IC41 directly overwrote it. Aliases/PEC/helper writes remain outside coverage.

0.86 adds only bounded earlier call decisions: 15 known 86b0be–86b11e TBs, actual move-source probe at dc9166 if MOV_rr using read bank, first compare in 86b0be if supported GPR CMP, and region category for actual MOV_rdisp input at dc915e after original load. No extra memory access, no arbitrary address or value emitted. Fixed public MMIO address may be emitted only if matched. Last 64 selected exit records, within 128 ring; all links use exact serial. Existing two compare probes remain mandatory, optional classifications are not assumed. Results pending.


0.86 verified build and smoke run 52562675149. C55 unchanged B102 2,628,612,655 virtual ns six uniform frames. Exact observed source chain dc915e MOV_rdisp word load other_memory → first CMP86b0be. Fourteen CMP/JMPA Z fallthrough, last CMP86b11e true taken to86b202, not fallback. MOV_rd immediate at86b202 is actual previous observed source of MOV_rr dc9166, both resumed CMPs read dc9166 backing bytes. No guest values/encoded constants reported. Generic other_memory is not enough to identify physical region.

0.87 classifies selected load using actual flat address-space translation under RCU (core backing, local SRAM, XBUS, ROM, ROMD, RAM, IO/unassigned). Bounded last 16384 successful ordinary TCG data stores record effective address and width privately with TB PC/serial, report only byte coverage, single same-address write TB and distance before selected input, no address/value. Address equality is not complete backing alias provenance; excludes odd-word helpers, PEC and direct register backing writes. No guest modifications. Results pending.


0.87 verified run 52565639606 build/smoke success. Actual input read resolves to SoC local SRAM. Exact effective-address match both bytes from one ordinary CPU store in TB9219b2, five executed TB entries earlier, within independent64 path. 16384 latest ordinary stores retained. B102 unchanged at 2,628,570,563 virtual ns six uniform frames, original unchanged. No proof of all alias writers.

0.88 tags actual completed store_data events from selected TB9219b2 with decoder instruction PC/category (normal decoder execution, never insn_start). Selected MOV/PUSH source probes observe actual bank pointer or already-used memory source address; SFR class separate. Last 8192 ordinary GPR stores and 16384 ordinary memory stores retain only internal addresses/PC metadata; outputs single matched source-writer PC/TB and relative serial, byte coverage, no payloads or host/data addresses. Direct aliases, alternate writers not fully covered. Results pending.


0.88 verified run 52568255186 build/smoke success. SRAM input exact same-address writer instruction 9219fa MOV_indr; observed GPR source both bytes from actual GPR write9219f4, same TB9219b2, exact prior-source link. C55 unchanged B102 2,628,557,378 virtual ns six uniform frames. No raw data/host addresses.

0.89 carries one further bounded source hop through the exact 9219f4 GPR store event to 9219fa. Decoder category and ALU operation (if any) are metadata, not encoded values. A GPR source uses actual register-bank backing byte coverage, a memory source the actual load address and its flat region/previous ordinary store, only fixed public MMIO can be named. Immediate value is never reported, ALU source explicitly partial. Exact prior-instruction serial required; no full taint reconstruction or guessed data. Results pending.

0.89 verified run 52570696265 build and smoke success. Actual unchanged C55 B102 2,628,608,832 virtual ns, six uniform frames. Source 9219f4 ALU_ri AND, actual primary GPR operand both backing bytes observed written at 9219f2 within same TB9219b2. 0.90 expands bounded primary-input observation across this single TB, including common shifts, unary operations and byte-extension load. Snapshot walks retained actual writes until another TB, ambiguous writer, unclassified operation or 16 entries; parser validates chain from original exact source PC/serial. No operand contents, other-input completeness or guest changes. Results pending.

0.90 verified run 52573617279: both jobs success, unchanged C55 B102 at 2,628,533,717 virtual ns and six uniform frames. Bounded chain 9219f4 AND <- 9219f2 MOV_rind (soc_local_sram); both read bytes traced to an ordinary write in TB dbbfae 11 TB serials earlier, exact writer instruction unknown in 0.90. 0.91 extends instruction/source tagging to that TB and propagates metadata for the exact same-address selected store to the load's chain row. No content or dynamic addresses. Do not infer a particular device fault. Keep existing B102 control assertion; any candidate that changes B102 must be evaluated separately with unchanged input and actual LCD trace, not classified as failed boot solely from that assertion.

0.91 verified run 52576543721 build/smoke success, C55 unchanged B102 at 2,628,543,816 virtual ns, six uniform frames. Exact selected memory writer at dbbfae MOV_ipost reads another soc_local_sram word, both bytes previously written by TB92110c (160 TB serials earlier). 0.92 begins selected-TB observation there and propagates bounded six-node primary ancestry through matched ordinary memory/GPR stores at actual source-read time; parser verifies monotonically earlier exact PC/serial, rejects duplicates. GPR data-source tagging excludes postincrement/predecrement destination-pointer updates, and no payload is exported. A partial chain is not a complete provenance proof. Results pending.

0.92 verified run 52579026321, both jobs success. Unchanged C55 B102 at 2,628,611,332 virtual ns, six uniform frames. Nested chain now includes actual 92113e MOV_dispr <- 921138 MOV_rdisp from soc_local_sram, both source bytes observed written by TB9210f0 11 TB earlier. 0.93 extends source tagging across nearby TB start addresses 921000..9211ff (plus previously selected TBs) and bounded 12-node ancestry, with public fixed-whitelist short-SFR classification only. No data addresses, payloads or extra guest reads. Results pending.
