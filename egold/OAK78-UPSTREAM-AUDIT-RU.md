# Аудит OAK78 / PMB7850: локальная и upstream-реализации

Дата: 2 января. Сравнение исходников; собственная реализация не заменяется. Локальная ветка: `egold-experimental`. Upstream: [QEMU 74289e04](https://github.com/siemens-mobile-hacks/qemu-pmb887x/commit/74289e04de80cc59ea56bab6627de62d1b03f5da). Физические эталонные тесты: [egold-dev 1fbfd7e6](https://github.com/siemens-mobile-hacks/egold-dev/commit/1fbfd7e62184f522fefe2a186362246a30ac0144). Аудит проверяет код и assertions тестов; физическое устройство при аудите не запускалось.

| Подсистема | Совпадения и различия | Значение для дальнейшей работы |
|---|---|---|
| ISA / PSW | Основные 36-битные Z/M/E/N и обычные формулы C/V/L сдвига согласуются. Локальный интерпретатор отклоняет сдвиги с абсолютной величиной больше 36; upstream задаёт результат и флаги для таких значений. | Не доказана полная равнозначность ISA. Проверить по физическому эталону и наличию такого случая в C55, не переносить вслепую. |
| IRQ | Базовое flags&enable и три группы OAK v2 совпадают. Upstream отдельно учитывает NMI, границы fetch и повтор; локальная модель учитывает задержку/trap и вложенность, но не доказана эквивалентность во всех случаях. | Сравнивать наблюдаемые категории; не считать все IRQ ошибочными. Физический MCS-тест проверяет, что сами flags не вызывают IRQ, повтор TOMCU может дать новый запрос. |
| Сброс / MCS | Базовый захват свободного семафора, передача ожидающему и нулевой статус владельца имеют физические тесты. Локальный сброс очищает обе стороны, upstream сохраняет владельца MCU при DSP reset. Отличается обработка release не владельцем; эти две детали пока подтверждены только статическим сравнением моделей. | Проверить соответствующее обращение и физическое поведение, затем менять. |
| XBUS | Локальная модель делит 512 слов RAM с MCU; upstream синхронизирует доступы к DSP и реализует атомарные byte/word операции. | Содержательное расхождение по данным XBUS не доказано. Не подменять память или ответы. |
| ACS | Подтверждённая отдельная модель сохранения состояния отключённого ACS уже реализована. В исходной C55 не наблюдалась соответствующая категория до ошибки. | Проверить совместно в B/C; отдельный повтор не нужен. |
| XBIU | Реализована задержка 600 нс для измеренного чтения напрямую отображённой внутренней MCU RAM. Upstream имеет отдельный таймер завершения. В C55 не наблюдался соответствующий узкий маршрут до ошибки. | Не экстраполировать тайминг на остальные обращения; включить совместно в B/C. |
| I²S | **Конкретный новый пробел:** локальная модель одновременно продвигает оба FIFO по упрощённым периодам 3264/6528/13056, IRQ требует совпадения обоих порогов. Upstream реализует измеренные 2368/2176/3264 × делитель 1/2/4, чередование каналов по полукадрам, извлечение слова на старте, порог IRQ канала 1. Сброс DSP сохраняет позиции и control; полный chip reset очищает их. | Наиболее предметный следующий шаг: установить, активирует ли C55 I²S до первого Wrong Software. Только при наблюдаемом использовании переносить точную измеренную модель. |
| Cipher RAM | Физический тест описывает повторение окна памяти; upstream создаёт alias, локальная модель покрывает только основной диапазон. | Проверить обращение к зеркалам; не менять без наблюдения. |
| Тактирование / синхронизация | Исправленные измеренные частоты и CLK_REQ.DSP уже проверены. Локальная paced модель исполняет до восьми инструкций и назначает следующий deadline; upstream синхронизирует ядро с уже прошедшим виртуальным временем, учитывает остаток циклов и debt. | Это отдельная архитектурная разница, но повторять уже проверенный квант 1/8 бессмысленно. |

## Ссылки на исходники и аппаратные эталоны

* [Локальное ядро ISA и PSW](https://github.com/jeka1202/qemu-siemens-web/blob/egold-experimental/egold/oakdsp/oak_native.c), [upstream Teak translator](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/target/teak/translate.c), [upstream op_helper](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/target/teak/op_helper.c).
* [Локальные DSP-периферия и IRQ](https://github.com/jeka1202/qemu-siemens-web/blob/egold-experimental/egold/oakdsp/pmb7850_dsp.c), [upstream IRQ controller](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral/interrupt.c).
* [Физический MCS](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/mcs.c), [upstream MCS](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral/mcs.c).
* [Физические I²S](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/i2s.c), [chip reset](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/chip-reset.c), [I²S format](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/i2s-format.c), [upstream I²S](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral/i2s-tx-v2.c).
* [Физический тест памяти](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/memory.c), [upstream peripheral mapping](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral.c).
* [Локальный мост](https://github.com/jeka1202/qemu-siemens-web/blob/egold-experimental/egold/oakdsp/pmb7850_oak_bridge.c), [upstream DSP kernel](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/dsp-kernel.c), [upstream core](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/core.c).

## Вывод

Независимый [нативный upstream запуск C55](https://github.com/jeka1202/qemu-siemens-web/actions/runs/53275288683) также вывел прежний Wrong Software. Это полезный сравнительный контроль, но различия адаптера платы не позволяют считать его изолированным A/B только DSP. Ни одно из перечисленных расхождений пока не доказано как первопричина. Комплексный A/B/C на одном локальном бинарнике приоритетен; после него один узкий observer активности I²S до ошибки предпочтительнее множества новых однотипных прогонов. Оригинальная FW24 и стабильная S-GOLD ветка не изменялись.


## Уточнение по трём оставшимся аппаратным различиям, 2 января

### MCS: два конкретных перехода состояния

[Аппаратный тест](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/mcs.c#L22-L37) подтверждает обычный захват, ожидание и передачу семафора после освобождения владельцем. Два отличия локальной модели от [upstream](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral/mcs.c#L78-L122) этим тестом не покрыты:

1. MCU владеет, DSP ожидает, DSP посылает release, MCU освобождает: upstream игнорирует release не владельца, затем передаёт семафор DSP; локальная модель отменяет очередь DSP.
2. MCU владеет, DSP ожидает, затем сбрасывается только DSP: upstream сохраняет владение MCU и очищает очередь, локальная модель очищает обоих владельцев.

Точные переходы позволяют провести независимый синтетический differential fixture, а не считать любое обращение к MCS значимым. Физическое поведение этих двух углов неизвестно; причинность C55 не подтверждена.

### Cipher RAM: зеркала реально измерены

[Физический тест](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/memory.c#L36-L44) проверяет три зеркала с шагом 64 слова, запись через основной блок и через зеркало в обе стороны. Непосредственно измерено первое слово каждого зеркала. [Upstream](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/hw/ifx/dsp/peripheral.c#L51-L58) отображает четыре повторения блока во всём 256-словном окне. Локальная модель покрывает только первый блок; чтение зеркала может не обслуживаться. Синтетическая проверка — оба конца каждого из четырёх блоков, соседние слова, отсутствие зеркала за границей. Это обоснованная аппаратная поправка, но ещё нет свидетельства её использования C55 до ошибки.

### Сдвиги OAK78: граница спецификации

[Физический корпус 915 инструкций](https://github.com/siemens-mobile-hacks/egold-dev/blob/1fbfd7e62184f522fefe2a186362246a30ac0144/unit/dsp/instructions-cases.txt) включает SHFC −36, SHFI −32 и +31. Случаи за абсолютной границей 36 не покрывает. [Руководство Atmel OAK, 1368C, стр. 9–10, 88, 112](https://dtsheet.com/doc/265568/atmel-at75c) документирует SV −36…+36, несмотря на 16-разрядный регистр SV. [Upstream](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/74289e04de80cc59ea56bab6627de62d1b03f5da/target/teak/op_helper.c#L517-L558) определяет поведение за границей, локальное ядро его отвергает. Это не доказанный аппаратный дефект в области допустимых операндов. Синтетические точки ±35/36/37 и крайние SV, positive/negative/zero, логический/арифметический сдвиг, C/V/L и ложное условие SHFC позволят различить модели, но не заменят измерение физического OAK. В комплекс подтверждённых поправок этот случай не добавляем.

Все эти уточнения — независимый статический аудит исходников и опубликованных аппаратных тестов; собственные физические прогоны не выполнялись. Приоритет загрузки остаётся на цепочке MCU/NOR, не на неподтверждённых DSP-гипотезах.
