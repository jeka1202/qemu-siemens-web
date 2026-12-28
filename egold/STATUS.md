# Siemens E-Gold (PMB7850) — журнал экспериментальной разработки

Цель: загрузка оригинальной прошивки Siemens C60 до изображения на LCD 101×80, затем работа кнопок, fullflash/VKP и файловой системы в Siemens Universal Web. Windows x64 первая целевая платформа; Linux после аппаратной проверки. Основная ветка S-Gold не изменяется.

**Статус на 2026-12-28 03:45 UTC:** оригинальная C60 FW27 исполняет основную прошивку, но рабочий экран пока **не получен**. Сборки выполняются через GitHub Actions и проверяются в Windows Server, не на физическом Windows 10. Не использовать эту ветку как готовый эмулятор.

## Источники и воспроизводимость

- QEMU: [siemens-mobile-hacks/qemu-pmb887x](https://github.com/siemens-mobile-hacks/qemu-pmb887x/tree/2538e0da40df842a2009849614e9c7bcc2cc0851) (GPL-2.0-or-later, точный коммит).
- [hwdb PMB7850 board/register database](https://github.com/siemens-mobile-hacks/hwdb/tree/d8b71eca5df305e46f3f96cd2920fab945311d03).
- [egold-dev](https://github.com/siemens-mobile-hacks/egold-dev/tree/36b50f198be6b5c96657ab8e8f015e04610c241f), физические тесты C60.
- [Siemens C60 service documentation](https://firmware.center/firmware/Siemens/MC60%20%28Maguro%29/Service%20Docs/Manual_L25e_A60_C60_C61_MC60_V2.pdf): LCD, RTC oscillator, D0950 watchdog timings.
- [Infineon C166SV1 errata AI00006648](https://www.infineon.com/assets/row/public/documents/10/52/c166subs-2004-06-erratas-v1.4.pdf) — значение SP после SCXT.
- [Infineon C165UTAH](https://icdrex.com/wp-content/uploads/documentation/microcontrollers/C165UTAH.pdf), RTC chapter 13; [XC164 peripheral manual](https://www.keil.com/dd/docs/datashts/infineon/xc164_periph_um.pdf), RTC clock prescaler.
- C60 FW27 image and matching Siemens service updater from firmware.center are fetched temporarily by CI; no proprietary firmware is committed or bundled. Original dump is 14 MiB, logical offset 2 MiB, matched to 7,290,208 programmed bytes in the official vendor image. Recovered original low flash sector only. Cold boot vector is still missing, so diagnostic handoff through the vendor startup vector does **not** qualify as normal cold boot.

## Verified native Windows builds

| Version | Result | CI |
|---|---|---|
| 0.2 | BROM, SCU ID 6101, UART TX/RX, real C166 instructions from RAM | [52192901639](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52192901639) |
| 0.3–0.4 | Intel W30 NOR ID/CFI/PRI, 8/16 MiB | [52194910474](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52194910474) |
| 0.5 | CAPCOM1 CC7 register and original normal startup path after diagnostic reentry | [52199984605](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52199984605) |
| 0.6–0.7 | SRAM/IRAM overlays matching physical tests; CP register bank aliases; 22 checks | [52201159522](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52201159522) |
| 0.8 | C166SV1 documented SCXT/SP erratum fixed; 27 checks | [52202563515](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52202563515) |
| 0.9 | AMD LV128ML identification, MOVB bus writes, CFI/PRI, F0 read-array; firmware error 7322 resolved | [52207009343](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52207009343) |
| 0.10 | Board strap inputs, firmware errors 0361/0362 resolved; 34 hardware checks | [52208669868](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52208669868) |
| 0.11 | XBUS startup signature 1203 and SSC/CAPCOM IDs; 39 checks, AMD/Intel regression; 471E resolved | [52210025204](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52210025204) |
| 0.12 | RTC access, 32.768 kHz real counter and segmented reload chain, verified | [52212293858](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52212293858) |
| 0.13 | Startup mailbox HLE command 4/8 handshakes | [52213907785](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52213907785) |
| 0.14 | Epson S1D15G14 SSC and 101×80 framebuffer; original firmware itself selects and initializes LCD | [52214509951](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52214509951) |
| 0.15 | Additional observed startup mailbox commands 1/3/A/B; all six actual handshakes observed | [52215829229](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52215829229) |

The 0.11 image reaches a genuine firmware shutdown routine at PC 84B476. It rapidly toggles P4.1 and intentionally trips the D0950; the original firmware emits E202 because the RTC hardware access handshake at F0C8/F1CC is not implemented. The PMIC timing itself is correct and is not bypassed. Version 0.12 adds an RTC hardware model, not a firmware patch, and the actual guest passes E202. Subsequent startup fails in the XBUS mailbox: commands 4 and 8 at E806 remain without the completion bit 15, producing firmware code 4744. Native [transaction trace](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52213440542) captures both commands. The original firmware also confirms selectable Hynix 0x22 or Epson 0x25 LCD identities via P7.5/P7.7 input pulls; actual SSC uses F0B0 and FFB2.12. Version 0.14 implements the Epson controller and SSC transfers; packed RGB444 and indexed palette rendering passed synthetic hardware tests. The ORIGINAL firmware selects Epson, sends actual palette and initialization commands, and exits sleep at 0.231 s on 0.15. The QEMU console is 101×80, but all six original guest snapshots remain uniformly black. Firmware deliberately shuts down before display-on or RAM writes. Current trace confirms F606=0xBD is the power-on WDTCON value, not necessarily a failure. The firmware tests mask 0x26 against 0x04 to distinguish a pure software-reset case. BROM reads WDTCON at 0x316 and takes the serial boot path on PONR (bit 5), then expects a flash far jump at 0x7FFFC. That vector is missing from the supplied original image. The temporary diagnostic reconstruction of the missing jump targets the confirmed vendor routine at 0x7FFF0; it is not a verified cold-boot vector from a complete physical dump. [Test](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52217047053) confirms genuine BROM timeout and entry into original firmware without debugger PC changes, then real LCD initialization; still no image. Remaining repeated D503 errors come from the TWI controller's missing transfer completion (EC12.0 busy never clears, EC12.1 never sets). [Native trace](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52217224456) identifies descriptor words at EC80 (0162/0003/0032, address 0x31, register 3, data 0x32). Experimental TWI model 0.16 implements the observed MMIO, transfer timing, and D0950 register shadow, with unsupported addresses reporting errors. Exact D0950 reset-register values remain unverified. [Windows build/test passed](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52217545064): TWI completion, readback and unknown-slave NACK. [Startup trace](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52218360126) confirms D503 is gone; battery reading 4052 mV is above 3200 mV, but no red-key press selects shutdown mode. [Real red-key stimulus test](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52218573627) using EC-equivalent keypad raw input EF1A=0xD reaches boot mode 0x80; original firmware progresses into additional initialization before E002 software trap at AC488E, after which CAPCOM1 T0 polling at 861DCA stalls watchdog servicing. The display is still black. 0.17 introduces polled keypad input and 0.18 introduces CAPCOM1 timer/reload and overflow IRQs; capture/compare/external counter and full keypad matrix remain unimplemented. [0.18 CI](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52219025911). [Boot mode trace](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52216373690).

## Explicit experimental assumptions and limits

- Linear virtual A22/A23 wiring and legacy AMD autoselect index-4 mirror inferred from firmware, not hardware-probed.
- Board GPIO strap states inferred from original firmware checks.
- XBUS E800 ID 1203 inferred from original descriptor table. This is not real DSP emulation.
- PMB7850 RTC CLC.4 access gating inferred from firmware; oscillator/counter model documented, IRQ wiring not proven.
- Epson LCD controller and SSC tested with synthetic pixels, not an actual firmware image yet. Keypad, normal cold boot, Hynix, and many other modules still need work. No synthetic menu or static screenshot is presented as genuine execution.

Run results are under GitHub Actions on this branch. Firmware downloaded by CI is not included in artifacts. Source applications are kept in `egold/` and pinned QEMU source remains upstream.
