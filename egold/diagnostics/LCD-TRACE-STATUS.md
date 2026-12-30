# C55 FW24 — read-only differential display observations

Continuation of [prior STATUS history](../STATUS.md). Original image and native Windows executable remain unchanged (0.121).

## 2026-12-30 11:30 UTC — equal window comparison

[Run 52739407062](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52739407062) passed; 442338 actual TB entries; 816 selected data routes each raster. Exact shared terminal path length67 (prior run41; scheduling/interruption varies), common transfer entry 91aa68 and end 91aac4. A preceding common 8-entry motif occurs three TB entries before the suffix on the first route and one on the second. These observations are not a decoded call or decision.

| Equal history (TB entries each) | Shared distinct | First only | Second only |
|---:|---:|---:|---:|
|128|78|1|0|
|512|104|5|0|
|2048|138|241|185|
|8192|256|739|845|
|32768|491|2100|2638|

The earlier 2048-entry window diverges substantially but no condition or cause is established. First complete raster481.634ms, second first accepted block543.124ms, full second577.494ms; same Wrong Software image hash. Next parser-only study aligns existing timestamped public hardware categories to history windows before selected LCD data-route anchors. Category counts and timing bounds only; no raw guest addresses/values, no changed responses or guest.

## 2026-12-30 11:40 UTC — existing hardware events before LCD routes

[Run 52740980031](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52740980031) passed, 438745 actual TB entries, same image, 67 common terminal TBs, no event-ring eviction. Last 512 entries before each first selected route had two SSC transfers only. In equal 2048-entry windows, first raster had 4 existing MMIO events, second had 18; both two SSC. At 8192 entries, both had 36 MMIO events, second alone had 9 observed XBUS CPU accesses (539.055–539.157ms), before candidate second route after SSC542.077ms. At 100000 TB second retained 27 XBUS events and ten separate-region NOR read category events, 531.018–533.954ms; earlier first anchor history only49594 entries, so not a comparable count. No raw register values or protected contents. The timing does not prove a dependency on DSP, NOR or another subsystem. Next parser-only distinction is direction/class of observed XBUS events and actual existing native mailbox callbacks in the same windows; no model or firmware modification.

## 2026-12-30 11:50 UTC — XBUS and mailbox distinction

[Run 52742510435](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52742510435) passed, same original and real error RGB. 8192-TB window before second first route: four XBUS CPU reads539.021477–539.024016ms, five writes539.021939–539.123322ms, two actual mailbox model write events539.037554–539.037631ms. No accept/complete/unsupported/read model events in this window or the preceding retained100000 TB entries. The earlier blank-raster window of8192 has no XBUS or mailbox event, but 32768 has six mailbox writes. Thus this is a temporal difference, not evidence that OAK78 caused the error or that a particular device response was invalid. Next test checks recurrence of the category sequence elsewhere, without addresses/data, no changed firmware or response.

## 2026-12-30 12:00 UTC — recurrence of pre-display XBUS/mailbox categories

[Run 52744049389](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52744049389) passed; 436498 TB entries, unchanged image and same readable error RGB. The preceding 8192-TB second-route window contained exactly 11 service events (4 XBUS reads, 5 writes, 2 mailbox-model writes), 539.052246–539.154091ms. The same category-order sequence occurs 445 times in the retained 10020 service events: 11 earlier, the selected instance, and 433 later. Last previous instance ends534.374312ms. No truncation. This does not establish equality of data or address/physical behavior; it does disprove uniqueness of the *category order* at the error screen. Equal 128/512/2048 history statistics remain identical to 11:30 run; the terminal exact suffix varied (3 in this run), nearest display TB91aac4 on both, indicating that exact suffix length alone is fragile. No firm attribution to DSP/NOR/EEPROM/HW ID. Siemens [A55/C55 service manual](https://firmware.center/firmware/Siemens/C55%20%28Tuna%29/Service%20Docs/Manual_L25e_A55_C55_V12.pdf) contains no indexed exact Wrong Software or software check phrase. Preserve all diagnostics. The expected next evidence would be a reliable instruction-level caller/decision trace or authenticated public hardware/reference documentation; current block history and category patterns do not provide that evidence. Repeated identical category tests are not warranted; no guest patch, forced comparison or fabricated response.

## 2026-12-30 12:10 UTC — verified display-code mapping topology

[Run 52745842155](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52745842155) passed topology fixture and unchanged original observation, same real RGB. Read-only QEMU HMP flatview classification for three already observed display-path TB PCs 91aa50/91aa68/91aac4: uniquely mapped to CFI region with linear backing offset consistent with high 8 MiB mapping at both sample points (495.431 and 541.774ms); ordinary ROM/ROMD classification false at first sample and true at second. The first observation does not reveal mode contents or determine the reason for its state. This verifies topology, not the actual executed instruction contents at earlier transfer nor all addresses. New independent limited CALL/RET/JMP first-opcode classifier fixture is based on pinned [C166 decoder](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/target/c166/insn.decode), synthetic inputs only; it is not full disassembly or a call stack. No original code/stack/operand values reported.
