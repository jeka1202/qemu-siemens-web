# Siemens Universal Web 0.3 — portable Windows x64

1. Extract the entire ZIP into a writable folder.
2. Double-click START.cmd. The local WebUI and the bundled CX70 / FW56 snapshot boot automatically. No separate Python, Node, QEMU, COM pair or npm install is required. The browser opens http://127.0.0.1:8876/.
3. The firmware already contains BalletMini. Open it from the phone file manager; the local server is 10.0.2.2:9123.
4. For a different fullflash, use START-WEBUI.cmd, upload the image, select auto-detection and start.
5. Stop the virtual phone using the interface before closing the console. If the local ports are occupied, close the previous session instead of starting a second copy.

The snapshot is copied into a persistent working profile; the bundled image is not written by the default boot. Transparent HTTP is available but disabled at demo startup to preserve BalletMini/Opera Mini behavior. The legacy HTTP proxy is read-only and does not support modern JavaScript/authenticated pages. Do not expose the WebUI or its file-manager API to the public internet. Native file access is tested on CX70 FW56; other models use compatible OBEX where available.

## Components
- PMB887x emulator and QEMU 11.2.0: https://github.com/siemens-mobile-hacks/pmb887x-emu at 451186485c8ab6ad7dcaf7fc9dede0e8f8c31f13. Build and changes: https://github.com/jeka1202/qemu-siemens-web (workflow).
- BalletMiniServer MIT: https://github.com/siemens-mobile-hacks/ballet-mini-server at 77c196966de881eb9f1a93b9ac2027ebae837394; lightweight Python HTML/OBML adapter.
- BalletMini, GprsD archive: https://archive.perk11.info/elf/platform_SGOLD.html; user-authorized current CX70 snapshot.
- CPython embedded 3.13.17, Node 26.15.1, pySerial 3.5. Component licenses remain applicable.
- Linux build not yet included.

## Russian
Распакуй архив полностью и запусти START.cmd. Веб-интерфейс откроется автоматически, CX70 стартует с сохранённого образа. Для загрузки другой прошивки запусти START-WEBUI.cmd. Python и Node устанавливать не надо. Файлы профиля сохраняются отдельно в webui/phones. Прозрачный HTTP по умолчанию выключен для совместимости с BalletMini. При необходимости включи его при новом старте телефона.
