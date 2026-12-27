# Siemens E-Gold bring-up 0.1 (experimental)
Separate from Siemens Universal Web / PMB887x. This is a real C166/C167 instruction-execution experiment, NOT a working phone emulator. No synthetic phone screen or successful boot is claimed.

## Run
Python 3.11+ on Linux or Windows.
```
python -m pip install -r requirements.txt
python -m unittest -v test_probe.py
python probe.py /path/to/C60.bin --model C60 --report result.json
```
For a verified firmware entry use `--entry 0x800000`. The default entry points are diagnostic candidates, not a verified reset sequence. The original image is read-only and its hash is checked after the run.

The current probe uses a 24-bit logical address view, a native C167 core and its supported registers; it stops at unknown registers, reset or instruction budget. It includes an optional tentative 2 MiB low-address RAM window and optional external IROM mapping. It does not yet implement the verified PMB7850-specific address decode, native boot ROM, SRAM controller, NOR command set, SALZBURG, LCD, keyboard, SIM, DSP, BTS or filesystem access. Some logical 16 MiB images may contain RAM and ROM snapshots; executing at a candidate address isn't proof of a handset boot.

## Sources
* [OpenC166](https://github.com/Dante383/openc166), MIT, pinned wheel 0.7.122 (2026-12-26): CPU simulator and decoder, originally developed for ECUs, not phones.
* [Siemens A60/C60/C61/MC60 repair manual](https://firmware.center/firmware/Siemens/MC60%20%28Maguro%29/Service%20Docs/Manual_L25e_A60_C60_C61_MC60_V2.pdf): PMB7850 E-Gold+ V3.1, C166S, memory, display and peripherals.
* [PMB7850 product brief](https://pdf.dzsc.com/PMB/PMB7850.pdf).
* [Siemens E-Gold reverse engineering guide](https://siepatch.dev/en/docs/reverse-engineering-egold/how-start/): logical dump base and separate RAM.
* [MobJoy v0.3](https://mobjoy.narod.ru/): historical emulator targeting PMB6850 and claiming M55/A60/C60/MC60 peripherals. The author archives were downloaded and inventoried. The supplied 2 KiB GEN_BOOT.BIN is described as internal processor ROM; it was tested as an opt-in IROM (not bundled). The legacy Windows executable was not run.
* Test input catalogs: [C60 FW27](https://firmware.center/firmware/Siemens/C60%20%28Lion%29/Flash%20Files/v.27/ff/) and [M55 FW91](https://firmware.center/firmware/Siemens/M55%20%28Barracuda%29/Flash%20Files/v.91/ff/). Images are not distributed with the experiment. Test reports contain only diagnostic metadata, not firmware or phone data.

Next acceptance: real reset/bootcore execution, correct memory decode and flash IDs, implement unknown SFRs and interrupt sources in small verified steps, then actual LCD output.

## Результаты первого этапа / 2026-12-27

Проверено в [GitHub Actions #52190700675](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52190700675): 6 автоматических тестов, оригинальные C60 FW27 и M55 FW91. Образы взяты из публичного каталога только на время CI; не входят в архив и не менялись.

- C60: 14 МиБ логического дампа (база 0x200000), SHA-256 1419d68dbaea4eed68ede4f29a51d12667696a1187a96bb0efd1c5bbf9695c59.
- M55: 16 МиБ логического дампа (база 0), SHA-256 d274a6cb85651e5ad846a157bc6c18373f0f2db784c88a0b11e59f563975b26d.
- В режиме примитивной ROM-карты оба образа выполняли 18 инструкций с 0x800000 до первого обращения на запись в низкую память.
- С экспериментальной RAM-картой оба прошли 59 573 инструкции и 5 956 записей в RAM; далее WDT reset в 0x800FA2 (C60) или соответствующем участке M55, до EINIT.
- Отдельная диагностика с замороженным watchdog: 8 382 368 инструкций и 16 640 записей, затем остановка на отсутствующей области 0xF5FC–0xF5FF. Большое число инструкций **не доказывает полезное выполнение**; возможны циклы/ловушки. Это НЕ успешная загрузка телефона.
- M55 с адреса 0 останавливается на ESFR 0xF1DC после 15 инструкций. Диагностика, разрешающая логирование отсутствующих регистров, выявила F014, F114, F134, F136, F13C; 200 000 инструкций, 1 229 неизвестных обращений, EINIT не достигнут.
- Исторический MobJoy v0.3 содержит s25_emul.exe, файлы настройки C60/MC60, Bootcore.bin (64 КиБ) и GEN_BOOT.BIN (2 КиБ). С последним в режиме IROM старт C60 с адреса 0 прошёл 18 инструкций и остановился на том же ESFR 0xF1DC. Это свидетельство общего недостающего аппаратного блока, не доказательство совместимости IROM со всем PMB7850.

Запуск отдельных диагностик:
```sh
python probe.py C60.bin --model C60 --entry 0x800000 --low-ram --instructions 1000000
python probe.py M55.bin --model M55 --entry 0 --low-ram --observe-unmodelled --instructions 200000
python probe.py C60.bin --model C60 --entry 0 --low-ram --irom gen_boot.bin --instructions 200000
```
Флаги `--observe-unmodelled` / `--freeze-watchdog` только для исследования. Они не реализуют требуемое оборудование. Для следующего этапа нужно реализовать PMB7850 ESFR/SFR, точный диапазон внутренней RAM и поведение WDT на старте, прежде чем подключать LCD. Альтернативный CPU-кандидат: [C166 target в QEMU-pmb887x](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/master/configs/devices/c166-softmmu/default.mak); отдельная сборка C166 пока не проверена. S-Gold релизы не менялись.
