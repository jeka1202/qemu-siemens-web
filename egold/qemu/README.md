# Native E-Gold QEMU bring-up (0.2 experimental)
This is a hardware-level comparison with the OpenC166 experiment. No finished C60 handset or real LCD output has been verified.

Sources:
- QEMU fork, exact public commit [2538e0d](https://github.com/siemens-mobile-hacks/qemu-pmb887x/tree/2538e0da40df842a2009849614e9c7bcc2cc0851), GPL-2.0-or-later. Existing C166S target, PMB7850 SoC, BROM, SCU, XBUS, EBU, CGU, GPT, ITC, PEC, WDT, ASC, PORT, test machine and generic-board.
- [hwdb](https://github.com/siemens-mobile-hacks/hwdb/tree/d8b71eca5df305e46f3f96cd2920fab945311d03), exact register descriptions and C60 board.
- [egold-dev](https://github.com/siemens-mobile-hacks/egold-dev/tree/36b50f198be6b5c96657ab8e8f015e04610c241f), hardware reference tests and documented C60 reset/serial loader. Boot ROM is upstream and not distributed separately.

Current upstream C60 board describes real 2 MiB PSRAM and D0950 power ASIC, but no NOR flash or display binding. Therefore the QMP test distinguishes SoC start / mask-ROM UART handshake (if observed) from full firmware boot. The c166-test board has deliberately accelerated clocks and a RAM-backed address space; it is an ISA/peripheral test bench, not the actual handset.

Native build workflow is isolated to egold-experimental. No changes to S-Gold stable releases. No fullflash files in source or artifacts.
