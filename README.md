# Siemens Universal Web 0.3

Веб-интерфейс для аппаратного эмулятора мобильных телефонов Siemens на базе Infineon PMB887x (SGOLD / SGOLD2). Оригинальная прошивка работает внутри QEMU; браузер отображает настоящий LCD и передаёт нажатия виртуальных клавиш. Это независимый проект на основе открытого эмулятора сообщества Siemens Mobile Hackers, а не официальный продукт Siemens.

## Скачать

| Платформа | Релиз | Запуск |
|---|---|---|
| Windows x64 | [v0.3.0-win](https://github.com/jeka1202/qemu-siemens-web/releases/tag/v0.3.0-win) | `START.cmd` |
| Linux x64 (Ubuntu 24.04) | [v0.3.0-linux-x64](https://github.com/jeka1202/qemu-siemens-web/releases/tag/v0.3.0-linux-x64) | `INSTALL-DEPS.sh`, затем `START.sh` |

Linux-сборка нативная (ELF x86-64), без Wine и Windows-эмуляции. Системные библиотеки устанавливаются при первом запуске; Node.js уже включён в архив. Windows-релиз содержит собственные Python и Node.js.

### Linux

```bash
tar -xzf Siemens-Universal-Web-0.3-linux-x64.tar.gz
cd Siemens-Universal-Web-0.3-linux-x64
./INSTALL-DEPS.sh
./START.sh
```

Открыть [http://127.0.0.1:8876](http://127.0.0.1:8876) на той же машине. Для удалённого сервера открыть SSH-туннель с клиентского компьютера:

```bash
ssh -N -L 127.0.0.1:18876:127.0.0.1:8876 user@server
```

Затем открыть `http://127.0.0.1:18876`. WebUI не следует выставлять напрямую в интернет: файловый API имеет доступ к файлам хоста.

`START-WEBUI.sh` запускает интерфейс без автоматической загрузки демонстрационной прошивки. Для Windows аналогично используется `START-WEBUI.cmd`. Загружайте полноценные образы fullflash, а не отдельные файлы служебного обновления. Оригиналы сохраняются отдельно; изменения и VKP-патчи следует применять к рабочей копии.

Контрольная сумма Linux-архива (SHA-256):
```
78bb88961fba08cd91f26125f50a6f4a6fa5b5b974acaaabdf58e299ae7566d7
```

## Происхождение компонентов / Credits

Выражаем благодарность разработчикам Siemens Mobile Hackers, Azq2 и авторам оригинальных инструментов. Проект использует их наработки; собственными являются интеграция и доработки, перечисленные ниже, а не исходная аппаратная эмуляция.

| Компонент | Источник и роль |
|---|---|
| PMB887x-emu | [siemens-mobile-hacks/pmb887x-emu](https://github.com/siemens-mobile-hacks/pmb887x-emu/tree/451186485c8ab6ad7dcaf7fc9dede0e8f8c31f13), commit `451186485c8ab6ad7dcaf7fc9dede0e8f8c31f13`. Лаунчер, определение платы по fullflash, эмуляция телефонов и обработка OTP/EFA. [GPL v2](https://github.com/siemens-mobile-hacks/pmb887x-emu/blob/451186485c8ab6ad7dcaf7fc9dede0e8f8c31f13/LICENSE). |
| QEMU 11.2.0 | [Azq2/qemu-pmb887x](https://github.com/Azq2/qemu-pmb887x/tree/0a9c588e71460e68cc5c9b96b68ad020a95094a1), закреплённый QEMU-подмодуль `0a9c588e71460e68cc5c9b96b68ad020a95094a1`. CPU, аппаратные устройства, LCD, UART, виртуальная GSM/GPRS-сеть. |
| База аппаратных плат | [siemens-mobile-hacks/hwdb](https://github.com/siemens-mobile-hacks/hwdb/tree/1abdf97cb4a19c1aae54f14652d8a8db9d4895f7), подмодуль `1abdf97cb4a19c1aae54f14652d8a8db9d4895f7`. Конфигурации моделей и клавиш. |
| Другие upstream-подмодули | [Полный список .gitmodules](https://github.com/siemens-mobile-hacks/pmb887x-emu/blob/451186485c8ab6ad7dcaf7fc9dede0e8f8c31f13/.gitmodules), включая [bts-emulator](https://github.com/siemens-mobile-hacks/bts-emulator). Сборка использует встроенную BTS QEMU; отдельная общая BTS для нескольких телефонов здесь не интегрирована. |
| BalletMiniServer | [siemens-mobile-hacks/ballet-mini-server](https://github.com/siemens-mobile-hacks/ballet-mini-server/tree/77c196966de881eb9f1a93b9ac2027ebae837394), commit `77c196966de881eb9f1a93b9ac2027ebae837394`. Автор: Kirill Zhumarin, 2018, MIT. Адаптирован локальный сервер OBML с облегчённым HTML-рендерером. [Оригинальная лицензия в репозитории](portable/work/ballet-mini-server/LICENSE). |
| BalletMini и GprsD | Исторический архив [ELF-приложений для SGOLD](https://archive.perk11.info/elf/platform_SGOLD.html); в демонстрационном CX70 уже присутствует настроенный клиент. |
| Патчи VKP | Каталог [patches.kibab.com](https://patches.kibab.com/); WebUI умеет искать, проверять и применять совместимые патчи. Патчи принадлежат своим авторам. |
| Дамп CX70 FW56 | Рабочий демонстрационный образ, предоставленный и разрешённый к публикации владельцем проекта. Исходная прошивка является историческим ПО Siemens; точный URL первоначального донорского дампа не зафиксирован. |
| Дополнительные тестовые прошивки | [firmware.center — Siemens](https://firmware.center/firmware/Siemens/). Для независимого теста использован [CX75 FW25](https://firmware.center/firmware/Siemens/CX75%20%28Phoenix%29/Flash%20Files/v.25/ff/). Этот дамп не входит в публикуемый архив. |
| Среда выполнения | [Python](https://www.python.org/) (Windows 3.13.17; Linux системный 3.12), [Node.js](https://nodejs.org/) 26.15.1, [pySerial](https://github.com/pyserial/pyserial) 3.5, [Tomli](https://pypi.org/project/tomli/2.4.0/) 2.4.0 для совместимости конфигураций TOML 1.1 в Linux. |

## Что добавлено в Siemens Universal Web

- Собственный адаптивный WebUI на основе ранее разработанного интерфейса проекта, с экраном телефона, виртуальными клавишами, настройками и файловым менеджером.
- Автодетект модели, отдельные профили прошивок, безопасная работа с копиями fullflash, резервное копирование и VKP-менеджер.
- Управление настоящим QEMU через QMP, TCP-канал USART, живой OBEX для файловой системы; не требуются виртуальные COM-порты для штатного режима.
- Исправление SNDCP/XID на стороне встроенной BTS для согласования GPRS без сжатия; опциональный прозрачный HTTP-прокси (выключен при старте демо для совместимости с BalletMini). Старые телефонные браузеры имеют ограничения по современному HTTPS/JavaScript.
- Локальная адаптация BalletMiniServer с облегчённым HTML → OBML преобразованием; не заменяет полноценный современный браузер.
- Нативная сборка Linux (Ubuntu 24.04 x64), совместимость с TOML 1.1, запуск без графического рабочего стола. Windows и Linux используют один WebUI.

## Что проверено

| Модель / прошивка | Linux: загрузка до рабочего LCD | Живой OBEX | Сеть |
|---|---|---|---|
| CX70 FW56 (демо) | Да | Список каталогов, запись/чтение 34-байтного файла, совпадение SHA-256, удаление | Регистрация в виртуальной GSM; локальный BalletMiniServer отвечает. Реальная страница в браузере гостя Linux не проверена. |
| CX75 FW25 | Да, после штатного пересчёта OTP на отдельной копии, исходный дамп сохранён | Список каталогов, запись/чтение 21-байтного файла, совпадение SHA-256, удаление | GSM отключён для этого теста. |

На Windows работа BalletMini с реальными сайтами подтверждена пользователем. Полная проверка всех моделей, всех ревизий прошивок, больших файлов OBEX и всех патчей пока не проводилась. Поддержка платы в upstream не означает подтверждённую загрузку любого fullflash. Аппаратная эмуляция ресурсоёмкая: на старых одноядерных виртуальных машинах запуск занимает несколько минут.

## Исходники и воспроизводимая сборка

- [Исходный WebUI и компоненты](portable/)
- [Windows: workflow сборки QEMU и исходные доработки](.github/workflows/build.yml)
- [Windows: упаковка](.github/workflows/portable-release.yml)
- [Linux: workflow сборки и упаковки](https://github.com/jeka1202/qemu-siemens-web/blob/linux-v0.3/.github/workflows/native-linux.yml)
- [Linux: точный успешный CI run](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52131778523)
- [Linux: исходный commit опубликованной сборки](https://github.com/jeka1202/qemu-siemens-web/tree/22c0f02260a496692cd88c173b60d70c1a5e15c3)

Для воспроизведения нативного бинарника workflow извлекает закреплённый upstream вместе с подмодулями, применяет точные исходные изменения SNDCP и HTTP NAT и компилирует QEMU. Обе кодовые правки и их регрессионные тесты доступны в workflow.

Лицензии соответствующих компонентов сохраняются: [GPL v2 PMB887x-emu](LICENSES/PMB887x-emu-GPL-2.0.txt), [MIT BalletMiniServer](portable/work/ballet-mini-server/LICENSE) и лицензии зависимостей. Названия, изображения и оригинальные прошивки телефонов принадлежат соответствующим правообладателям; описанное происхождение не является заявлением о передаче прав на них.

## English

Siemens Universal Web is an independent integration of the original Siemens fullflash with the open-source PMB887x/QEMU hardware emulator. It provides a browser UI, real LCD, virtual keys, profiles, TCP OBEX, VKP patch management, virtual GSM/GPRS and a local adapted BalletMini server. See the release links, exact upstream commits, credits, build workflows and tested-model matrix above. Linux x64 is native Ubuntu 24.04, without Wine; it requires system runtime libraries. The VM tests verified CX70 FW56 and CX75 FW25 boot and small bidirectional OBEX transfers; Linux guest web browsing and the other handset revisions remain unverified.
