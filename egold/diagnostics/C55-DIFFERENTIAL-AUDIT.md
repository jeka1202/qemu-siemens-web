# C55 fixed-build differential audit — 0.125

30 December 2026. Keep the existing native binary and original guest image unchanged. This is a scoped independent audit of selected model sources, prior CI evidence and the available references, not a claim that every source file has been reviewed.

## Evidence, and what is not excluded

| Area | Established by actual observations or independent synthetic tests | Still open |
|---|---|---|
| Ordinary Intel J3A NOR | 8 MiB profile, 64 uniform 128 KiB blocks; read-ID and CFI markers, ordinary array mode and write-buffer geometry, busy read-array handling verified on dummy images. 62/62 ordinary buffered writes complete on original FW24; increasing duration and correcting command behavior do not change Wrong Software. | Physical flash revision of archived image and all real bus timing/command combinations, including exact physical lock status, remain unverified. Successful commands do not prove every read value. |
| Ordinary full-array address decoding | New [frozen 0.125 audit](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52813629069): previous [test_j3.py](../nor/test_j3.py) intentionally grounds A21; the C55 trial wires all 22 word-address lines. Independent read-only synthetic 8 MiB using same SRAM/flash pin arrangement, all 64 erase sectors sampled twice: 128/128 word reads and 256/256 byte lanes match at high 8 MiB; backing unchanged. | This is the high-address ordinary array in the configured model, not proof of physical C55 wiring, timing, or other read modes. |
| EEPROM / image completeness | The reference has 8 MiB and a pinned SHA; original [C55/2128 Level 2 manual §11](https://www.lost-manuals.com/pdf/siemens--c55-2128--service--ID1167.pdf#page=17) distinguishes common software and customer-specific initialization. | An ordinary fullflash does not independently establish the corresponding factory chip state, complete initialization, or bootability on actual hardware. No separate factory contents assumed or reconstructed. |
| C166 flags, instruction execution, interrupts | Prior [physical C60 comparisons](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52423667733): 4632 selected exact matches; 253 long-division cases with invalid mathematical inputs differ. Physical-reference ITC, PEC, pointer delay and independent caller/return fixtures were checked. | Coverage is selective, on earlier native versions and C60 reference hardware. [egold-dev](https://github.com/siemens-mobile-hacks/egold-dev/blob/fad62f68c7d44467e6309882af94884cc8369212/README.md) publishes additional sequence, branch, random, stack and other corpora. Audit actual coverage before interpreting CPU as ruled out. |
| DSP OAK78 | [Mailbox model](../mailbox/pmb7850_mailbox.c) is explicitly limited to a C60-inferred startup handshake. The completion latency is experimental, not a measured DSP execution model. Actual C55 events include unsupported requests. | Does not emulate the DSP instruction set or firmware; no causal link to Wrong Software established. An unsupported request or a temporal event before the LCD transfer is not proof. |
| Wrong Software / B102 | On 0.121 the first error raster is ~0.577 s and B102 ~2.615 s. IC41 and shared display paths establish LCD service, not message selection. [0.125 original acceptance](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52788437280) reproduces the same genuine raster and no menu. | Root cause at the condition selecting the message, rather than its rendering or later B102, remains unknown. The two diagnostics must not be conflated. |

Earlier C60 had a proven ordinary-vs-special-region read-routing discrepancy and passed E002 in its specific controlled trial. The analogous read-routing correction on **MC60 FW10** did not remove E002 ([control/candidate run](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52387184482)). Neither establishes a C55 cause or licenses transferring device-specific state across variants.

## Independent C55 image candidates

Search results are catalog/provenance leads only, not acquired files. The historical [SiemensMania storage overview](https://www.siemensmania.cz/print.php?id=40) describes 8 MiB C55 and multiple flash vendor variants, so compare source versions and flash model separately. The frozen target models Intel J3A, not all historically sold C55 hardware.

| Candidate | Source | Current status |
|---|---|---|
| FW24 LG1 | [firmware.center](https://firmware.center/firmware/Siemens/C55%20%28Tuna%29/Flash%20Files/v.24/ff/) | Existing baseline 8 MiB. Second file marked as someone's own backup; provenance/ordinary test suitability unverified, not downloaded or used. |
| FW14 Intel | [Historical Siemens-club link reference](https://groups.google.com/g/fido7.ru.cellular.prog/c/SiSvuEB-BVk) | Historical archive name; no live ordinary stock file verified. |
| FW18 | [Historical GSM discussion](https://forum.gsmhosting.com/vbb/f339/c55-repair-help-please-106773/) | Firmware version mentioned, no reliable available original reference. |
| FW21 CZ/SK | [SiemensMania repair archive listing](https://www.siemensmania.cz/content.php?id=746) | New candidate version found in historical listing; site retrieval failed and stock provenance not established. |
| FW24 LG91 | [Old catalog](https://www.shram.kiev.ua/mob/proshsiemens.shtml) | Historical links no longer verified working. Flash-model match not established. |
| C55 Intel 8917 archive | [Service catalog](https://service-gsm.net/Siemens%20%26%20Benq/-Joker-/Flash%20files/FullFlash/C55-240404_8917.rar/) | Paid access; version and pristine origin not inferred from filename. No purchase. |

No independent bootable ordinary image verified or executed in this pass. Don't use personal/modified/unknown archives as known-good controls. Do not interpret a WinSwup update package as a complete bootable NOR image.

## Controlled comparison criteria

For each legitimately available ordinary reference, first verify origin, firmware version and hardware compatibility, record size/whole-image hash and ordinary layout completeness without reading or emitting individual device information. Preserve original file, same 0.125 artifact, compatible board/flash profile, identical virtual boot stimulus, and compare screen progression, timing of first recognizable error and shutdown. Only if independent compatible samples become available, do controlled comparisons using privacy-preserving fixed-category trace summaries; do not publish raw guest dumps, logs or identifiers. A shared failure is not by itself proof of a shared subsystem, especially where the same emulator or incomplete input state is shared. A divergent failure is a diagnostic direction, not proof that it has been fixed.

The [egold-dev README](https://github.com/siemens-mobile-hacks/egold-dev/blob/fad62f68c7d44467e6309882af94884cc8369212/README.md) documents independently captured physical C60 reference tests. Ordinary C55 chip/board behavior would be a useful separate physical reference; no C55 peer results or support-package files were verified in this pass. No outside contact sent. Do not block independent ordinary hardware audits on finding the Infineon SDK.

## 18:35 UTC — conditional branch audit on frozen 0.125

[Physical C60 flow corpus](https://github.com/siemens-mobile-hacks/egold-dev/blob/fad62f68c7d44467e6309882af94884cc8369212/unit/isa/corpus/flow.pl) and matching golden B8D0C750 enumerate all 16 conditions and all 32 PSW combinations for each form. [Run 52814094546](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52814094546) succeeded on unchanged native 0.125: JMPR and JMPA, 1024/1024 direct single-instruction outcomes and unchanged condition flags. No phone image was involved. This independently excludes the tested direct condition-selection discrepancy, not arbitrary timing or every instruction sequence. Next [indirect/call audit](https://github.com/jeka1202/qemu-siemens-web/commit/0c373622d325efa896775cf6641525d7bfa94e93) checks the three distinct remaining forms JMPI/CALLA/CALLI, including normal return-word/SP behavior from physical goldens.
