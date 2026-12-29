# Siemens E-Gold 0.2 — нативный QEMU C166 (эксперимент)

> Исторический отчёт версии 0.2. Для современных Windows-сборок см. [актуальную инструкцию](E-GOLD-WINDOWS-RU.md) и [журнал результатов](STATUS.md).

## Что подтверждено
- QEMU 11.2.0, Linux x64, отдельный target c166-softmmu, [сборка #52191541399](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52191541399), [архив](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52191541399/artifacts/18009156192).
- В реальной конфигурации платы `generic-board,board=siemens-c60.toml` обнаружен PMB7850; SCU ID (0xF00E) = 0x6101. Первые 16 байт встроенного BROM совпали с физическим дампом из egold-dev (2 КиБ, SHA256 4910f1d998061848aa52cc67dffbf7814c331aaf9f1f555ead8252172d9de8ba).
- В полноценной C60-конфигурации BROM выполнил протокол UART: sync 0x55 → 0xA0, приём 6-байтной собственной тестовой программы и XOR → 0xA5. Проверка QMP: PC=0x00FA04, R0=0x1234 (ожидаемый результат программы). [CI #52192350791 и отчёты](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52192350791/artifacts/18008622558). Первый одиночный sync иногда не успевал к автобауду; ограниченные повторы и раздельная передача байтов исправили тест.
- На независимом `c166-test` с `peripheral-profile=pmb7850` проверено чтение SCU ID и логическое размещение реальных C60 FW27/M55 FW91 как ELF PT_LOAD. Это тестовая RAM-карта, а не эмуляция физической NOR. В C60 с адреса 0 отсутствует загрузочная область; M55 дошёл до PC=0x0008A6/0x0008AA, SYSCON изменился на 0x34C6. Экран и загрузка ОС не подтверждены. Исходные файлы не менялись. В отличие от полноценной C60-платы, у c166-test проверка BROM prefix и UART A0 в первой попытке не прошла — поэтому не выдаём этот стенд за телефон.

## Источники
- [QEMU-pmb887x, 2538e0da40df842a2009849614e9c7bcc2cc0851](https://github.com/siemens-mobile-hacks/qemu-pmb887x/tree/2538e0da40df842a2009849614e9c7bcc2cc0851) — GPL, ядро C166S, PMB7850: CPU, SCU, XBUS, EBU, CGU, GPIO, WDT, ASC0/1, GPT, ITC, PEC, маска ROM, generic-board.
- [hwdb, d8b71eca5df305e46f3f96cd2920fab945311d03](https://github.com/siemens-mobile-hacks/hwdb/blob/d8b71eca5df305e46f3f96cd2920fab945311d03/soc/c166/pmb7850.cfg) — таблица регистров из M55 FW91, BROM, реальных тестов C60. Ранее неизвестные ESFR: F1DC = SCU.SYSCON1; F014 = XBUS.XADRS1; F114 = XBUS.XBCON1; F134/F136 = PORT.P8ALT0/1; F13C назначение в map не подтверждено. QEMU SCU на этом этапе моделирует сброс и измеренные константы, не все функции.
- [egold-dev, 36b50f198be6b5c96657ab8e8f015e04610c241f](https://github.com/siemens-mobile-hacks/egold-dev/tree/36b50f198be6b5c96657ab8e8f015e04610c241f) — BSP и тесты физического C60, карта памяти, последовательность BROM.
- [MobJoy v0.3](https://mobjoy.narod.ru/) и [OpenC166](https://github.com/Dante383/openc166) — предварительный этап 0.1, отдельный диагностический бэкенд. Нативное QEMU ядро предпочтительнее, так как уже имеет C166S и реальные периферийные блоки.
- [Service manual A60/C60/C61/MC60](https://firmware.center/firmware/Siemens/MC60%20%28Maguro%29/Service%20Docs/Manual_L25e_A60_C60_C61_MC60_V2.pdf) — схема и размеры памяти.

## Блокер до полной загрузки
В upstream board C60 есть 2 МиБ PSRAM и PMIC D0950, но отсутствует NOR и LCD. [Анализ логических дампов](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52191641507): C60 содержит 14 МиБ логического пространства, первые 2 МиБ логического окна 0x200000..0x3FFFFF пусты, уникальные непустые данные лежат в 0x400000..0xEFFFFF. Это нельзя автоматически трактовать как сырой образ одной 8-МиБ микросхемы; нужно определить физические банки, CFI/FlashID и адресные линии для конкретной модификации. M55 — 16 МиБ логического пространства, включает часть начальной области. Следующий этап: модель флеш-памяти и правильное отображение reset→bootcore→прошивка, затем дисплей. Не использовать тестовые обходы как доказательство работы ОС.

Ни одна скачанная прошивка, донорские данные, отдельная копия Boot ROM или MobJoy executable не опубликованы. Изменения только в egold-experimental; рабочие S-Gold-релизы сохранены.
