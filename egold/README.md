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

The current probe uses a 24-bit logical address view, a native C167 core and its supported registers; it stops at unknown registers, reset or instruction budget. It does not yet implement the PMB7850-specific address decode, on-chip boot ROM, SRAM, NOR command set, SALZBURG, LCD, keyboard, SIM, DSP, BTS or filesystem access. Some logical 16 MiB images may contain RAM and ROM snapshots; executing at a candidate address isn't proof of a handset boot.

## Sources
* [OpenC166](https://github.com/Dante383/openc166), MIT, pinned wheel 0.7.122 (2026-12-26): CPU simulator and decoder, originally developed for ECUs, not phones.
* [Siemens A60/C60/C61/MC60 repair manual](https://firmware.center/firmware/Siemens/MC60%20%28Maguro%29/Service%20Docs/Manual_L25e_A60_C60_C61_MC60_V2.pdf): PMB7850 E-Gold+ V3.1, C166S, memory, display and peripherals.
* [PMB7850 product brief](https://pdf.dzsc.com/PMB/PMB7850.pdf).
* [Siemens E-Gold reverse engineering guide](https://siepatch.dev/en/docs/reverse-engineering-egold/how-start/): logical dump base and separate RAM.
* [MobJoy v0.3](https://mobjoy.narod.ru/): historical emulator targeting PMB6850 and claiming M55/A60/C60/MC60 peripherals. Not incorporated, binary and actual fullflash boot not verified.
* Test input catalogs: [C60 FW27](https://firmware.center/firmware/Siemens/C60%20%28Lion%29/Flash%20Files/v.27/ff/) and [M55 FW91](https://firmware.center/firmware/Siemens/M55%20%28Barracuda%29/Flash%20Files/v.91/ff/). Images are not distributed with the experiment. Test reports contain only diagnostic metadata, not firmware or phone data.

Next acceptance: real reset/bootcore execution, correct memory decode and flash IDs, implement unknown SFRs and interrupt sources in small verified steps, then actual LCD output.
