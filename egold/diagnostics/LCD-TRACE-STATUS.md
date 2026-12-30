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

## 2026-12-30 • Проверка вызовов от линии C/D дисплея C55 FW24

### Почему изменилась точка отсчёта

Порядок событий в открытой модели важен для поиска вызывающего кода.

1. [Переключение C/D](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/lcd/lcd.c#L754-L771) синхронно проходит через обработчик GPIO. В [сборке](../lcd/apply_pcf8812.py) после смены состояния уже есть маркер перехода в режим данных.
2. [SSC](../lcd/pmb7850_ssc.c) сначала ставит таймер. Вызов приёмника LCD происходит при завершении сдвига. Ближайший к этому событию блок CPU мог выполняться в ожидании. Приписывать ему отправку байта оснований нет.
3. [Рабочий поток LCD](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/lcd/lcd.c#L319-L329) обрабатывает очередь отдельно. [Счётчик PCF8812](../lcd/pcf8812.c) подтверждает принятый объём. Он не определяет, какая инструкция прошивки инициировала передачу.

### Что именно проверено

[Тест Windows 0.121 без прошивки](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52748410740) на [4409df1](https://github.com/jeka1202/qemu-siemens-web/commit/4409df1) подтвердил все 12 ожидаемых входов, вложенные CALLA → CALLR → CALLS и RETS → RET → RET с возвратом в каждое ожидаемое продолжение. В первых двух попытках стенд включал наблюдение поздно или останавливался по короткому таймауту. Теперь наблюдение включается до отсоединения отладчика, а стенд ждёт заполнения буфера. Регистры и программа стенда задаются только на отдельной синтетической машине без флеш.

Для оригинала используется [штатный запуск C55](../../.github/workflows/egold-c55-focus.yml) и опция `--lcd-calls` в [other_egold_cold.py](other_egold_cold.py) из ветки. Архив 0.121 поставляет прежний исполняемый файл и плату. Перед наблюдением проверяются архив и точный 8 МиБ образ FW24. Параметр QEMU `read-only=on` сохранён. Общие каналы отладки устройств, MMIO и экспорт кадров отключены. В CI остаётся структурное резюме, загрузки артефактов нет. Сеанс заканчивается после ранних кадров, поэтому B102 в нём не измеряется.

[Анализатор](lcd_call_trace.py) принимает один блок на инструкцию и сверяет флаги каждой записи. Обычный многокомандный блок не удовлетворяет этому условию. Для 16 последовательных порций по 102 байта в одной эпохе он связывает смену C/D, первую передачу и подтверждение объёма. Для каждой восьмёрки учитывается до 32 768 записей перед началом и после конца. Прямой вызов требует совпадения цели с наблюдаемым следующим входом, для пары дополнительно проверяются тип возврата и продолжение. Косвенные вызовы учитываются отдельно. Прерывание можно соединить с прерванным путём только при совпадении возврата RETI с исходным местом продолжения. Совпадение концов через разрыв даёт только кандидата. Для сопоставления вызовов не используются значения регистров, стека или оперативной памяти.

[Первая проверка FW24](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52749007200) на [bcef675](https://github.com/jeka1202/qemu-siemens-web/commit/bcef675) дала 955 355 записей в окне 456,216–606,340 мс. Совпадение места смены C/D между соответствующими страницами составило 8 из 8, ближайшего к первой передаче места CPU — 5 из 8. Первая восьмёрка завершилась в 481,628 мс, вторая в 577,503 мс. Одноцветный первый образец и точный известный RGB Wrong Software воспроизведены. В обоих путях видны совпадающие концы пар CALLS/RETS, но первичная обработка не доказала непрерывную вложенность ни на одной странице.

### Отмена входа в блок и граница доказательства

В [cpu-exec.c](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/accel/tcg/cpu-exec.c#L500-L544) QEMU печатает Trace до исполнения. Следующая пометка Stopped execution of TB chain before с совпавшим блоком и PC прямо указывает на отмену. [Повтор ввода-вывода](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/accel/tcg/translate-all.c#L694-L739) учитывается лишь при явной перемотке и повторном входе с соответствующими флагами. Совпадения двух PC подряд для удаления входа недостаточно.

[Уточнённая проверка](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52749535349) на [2bd99c1](https://github.com/jeka1202/qemu-siemens-web/commit/2bd99c1) исключила 6 643 отменённых входа. Осталось 947 968 записей, из них 148 отклонены при разборе. Полное линейное покрытие старших 8 МиБ подтверждено на обоих срезах flatview, ROMD для трёх известных мест только на одном. Это наблюдения топологии в отдельные моменты. Совпадение инструкции в файле с фактической выборкой в каждый момент не гарантировано.

- Результат C/D 8 из 8 и ближайшей к первой передаче позиции 5 из 8 повторился. До первого C/D в окнах по 8192 входа нашлись 145 и 151 совпадение прямого вызова с целью. С конца совпали 46 таких переходов подряд. Это длина общей части отфильтрованной последовательности, не глубина стека.
- В обоих кадрах на всех страницах есть одна и та же пара места прямого CALLS и цели вокруг C/D с наблюдавшимся подходящим RETS. Внутри интервала на первой странице по 1807 переходов за пределами известного окна, поэтому цепочку нельзя назвать непрерывно восстановленной.
- На втором кадре у 7 из 8 страниц найдена охватывающая и C/D, и первую передачу пара, на первом таких совпадений ноль. Для одного более раннего CALLS на первой странице второго кадра найден тот же адрес назначения в первом окне, но вызванный из другого места. Само совпадение назначения не доказывает, что оба вызова охватывали вывод. Поэтому следующая проверка отдельно ищет первое наблюдение ожидаемого продолжения после каждого входа.

### Два входа с общей целью и разный момент возврата

[Проверка 52749955395](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52749955395) на [0e9f7b8](https://github.com/jeka1202/qemu-siemens-web/commit/0e9f7b8) выбрала одну пару по заранее заданному правилу. Оба события LCD на первой странице второго кадра лежат между совпавшими концами прямого вызова. К той же цели до C/D первого кадра ведёт ровно один наблюдаемый прямой переход из другого места. В обоих окнах из 8192 входов найдено по одному такому вызову к этой цели. Это ограничение окна, не утверждение об уникальности во всей программе.

| Наблюдение | Первый кадр | Второй кадр |
|---|---:|---:|
| Вход с проверкой прямой цели | CALLS | CALLS |
| Записей от места вызова до C/D | 4383 | 2907 |
| Первое появление ожидаемого продолжения | до C/D | после первой передачи, в пределах первой порции |
| Перед продолжением наблюдается ожидаемый RETS | да | да |
| Входов ниже старших 8 МиБ до C/D после удаления подтверждённых IRQ | 1794 | 1795 |
| Завершение восьмой порции, мс | 481,631 | 582,217 |

В первом случае продолжение уже наблюдалось до C/D, поэтому считать этот вызов общим родителем обеих передач нельзя. Во втором последовательность согласуется с охватом переключения и первой передачи. Независимое подтверждение непрерывности ограничено исполнением вне известного отображения и непарным прерыванием. В обоих случаях начало пути в известном окне совпало на 12 входах. Длина общего конца последовательности прямых вызовов до C/D изменилась с 46 до 23, несмотря на то же контрольное изображение. Для проверки границы совпадения нужны классификация следующего перехода и контроль повторяемости.

### Почему 12 общих входов ещё не указывают на решение об ошибке

[Проверка 52750223670](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52750223670) на [fcd55ff](https://github.com/jeka1202/qemu-siemens-web/commit/fcd55ff) воспроизвела единственную пару и тот же порядок обоих возвратов. После 12 одинаковых входов оказалось прерывание, которое до C/D ещё не удалось связать с возвратом. Обе ожидаемые точки продолжения вызовов встретились позже расхождения. Один из непосредственных переходов с этой позиции зарегистрирован в обоих окнах перед C/D и в обоих растровых путях. Оснований приписать расхождение условному переходу выбора текста нет.

Предыдущая процедура исключала из сравнения только обработчики, целиком завершившиеся до выбранной точки. Незавершённое к этому моменту прерывание и ошибку восстановления контекста она не различает. Независимая проверка [модели входа и возврата C166](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/target/c166/interrupt.c#L220-L226) допускает поиск RETI и после передачи. Сопоставляются порядок вложенных прерываний и равенство ожидаемой позиции со следующим наблюдаемым входом. Никакое прерывание, содержащее C/D или передачу, из пути не вырезается. Этот критерий слабее полного восстановления контекста.

### IC41 охватывает начало вывода семи страниц второго кадра

[Windows 0.121, проверка 52750631761](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52750631761) на [f35d094](https://github.com/jeka1202/qemu-siemens-web/commit/f35d094) разрешила вопрос о прерывании. У двух разных CALLS совпали цель, все 12 входов от цели до первого прерывания, позиция перед ним, вектор IC41 и ожидаемое место продолжения. В обоих случаях после сопоставленного RETI действительно наблюдается это продолжение. Порядок отличается.

| Первая страница | Последовательность наблюдений |
|---|---|
| Одноцветный кадр | CALLS → 12 одинаковых входов → IC41 → RETI → продолжение → RETS → продолжение вызывающего кода → C/D → передача |
| Wrong Software | CALLS → те же 12 входов → IC41 → C/D → первая передача → RETI → продолжение → RETS → продолжение вызывающего кода до последней передачи первой страницы |

В первом выбранном интервале IC41 нет вложенных входов прерываний, во втором два. В первом кадре ни одно из восьми переключений C/D и ни одна из восьми первых передач не попали в сопоставленные интервалы IC41. Во втором соответственно 7 из 8 и 7 из 8. Последняя передача попала в такой интервал лишь на одной странице второго кадра. Счёт относится к событиям модели, а не к выполнению каждой записи в обработчике. Продолжение установлено по порядку входов, без чтения стека. Раннее [наблюдение 0.83](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52551301951) отдельно проверяло восстановление контекста и не связывало его с этими кадрами.

Полный второй растр в этом запуске завершился к 582,216 мс. После исключения 6639 отменённых входов осталось 959 122 записи, из них 143 отклонены при разборе. Ошибки хоста и срабатывания ограничения размера нет. Контрольный хеш реального изображения совпал. IC41 охватывает часть вывода, но сам по себе не свидетельствует ни о неисправности контроллера, ни об источнике сообщения.

### Контроль по другим интервалам IC41

[Итоговый запуск на Windows](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52750950854) на [58c6849](https://github.com/jeka1202/qemu-siemens-web/commit/58c6849) повторил порядок вызовов и соотношение 0 из 8 против 7 из 8. В двух ограниченных окнах вокруг растров удалось сопоставить 191 интервал IC41 по признаку RETI с точным продолжением. Шесть интервалов охватывали и переход в режим данных, и первую передачу хотя бы одной страницы. В 185 не наблюдалось ни одного из этих двух маркеров. В одном интервале могут начинаться несколько страниц. Контрольная группа допускает другие события дисплея.

Внутри двух выбранных обработчиков первые 21 вход совпали. Два следующих положения исполнения согласуются с разными выходами одного условного перехода по разметке исходного образа. Сравнение начала путей до первого различия включительно дало следующие результаты.

| Наблюдаемый путь внутри IC41 | Оба маркера начала страницы | Нет обоих маркеров |
|---|---:|---:|
| Как у выбранного входа перед одноцветным кадром | 0 | 106 |
| Как у выбранного входа перед Wrong Software | 6 | 77 |
| Ни один из двух префиксов не подтверждён | 0 | 2 |

Совпадение с началом второго пути недостаточно даже для предсказания передачи на LCD. При сравнении прямых вызовов до первого C/D в этих шести интервалах нашлись десять общих пар «место вызова и цель». Из них четыре не встретились в доступных частях 185 контрольных интервалов. Анализ отметил усечение либо отброшенную запись в 2 из 6 и в 2 из 185 интервалов. Поэтому четыре пары остаются кандидатами на обслуживание дисплея. Нельзя утверждать, что они уникальны, выбирают текст или служат причиной ошибки.

**Граница результата.** Зафиксирован путь от разных вызовов через IC41 до событий начала страницы в модели LCD. Причина выбора Wrong Software выше по потоку данных не установлена. Момент возврата IC41 подтверждён для двух выбранных входов. Непрерывная цепочка всех внутренних вызовов не восстановлена, в том числе из-за участков вне подтверждённого отображения. Выявленные различия совместимы с обычным обслуживанием уже подготовленного вывода. Причастность конкретного ответа NOR, DSP, PMIC или иного узла остаётся гипотезой. Нет основания менять ответ устройства или исход проверки.

Финальное окно 455,239–606,130 мс, 961 113 записей после исключения 6702 отменённых входов, 143 отброшены при разборе. Обе проверки покрытия старших 8 МиБ успешны. Все 16 порций подтверждены, растр №1 завершён в 481,687 мс, №2 в 582,285 мс. Укрупнение или дробление блоков TCG может менять виртуальные тайминги, поэтому времена не приравниваются к обычному запуску. Контрольный RGB SHA-256 Wrong Software совпал, исходный образ неизменен. Меню не появилось. В проверках не задавались значения отдельных аппаратных ответов, не применялись изменения гостя или инструмента сборки. Повторять этот запуск без новых критериев не требуется.

## 2026-12-30 13:10 UTC — lower address mapping after Codex audit

[Run 52755390295](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52755390295) passed, identical C55 image and correct reference rasters. Pinned [EBU implementation](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/ifx16/ebu/ebu.c) maps device aliases by device size. Both HMP flatview samples at 495.340 and 540.367ms show the entire lower 8 MiB mapped, of which exactly 6 MiB has CFI mapping consistent with lower linear alias; 0 ordinary CFI ROMD bytes at the first sample and 6 MiB at the second. Both previously observed lower transfer-adjacent PCs 2869c/286a0 map outside CFI. No raw mapping or contents examined. Thus some lower execution might be ordinary array aliases, but these particular sites are not; the remaining gap is not solved by assuming a simple mirror. Next fixed-schema diagnostic classifies only region types and aggregate counts of actual earlier LCD-window PCs compatible with two topology snapshots, not continuous maps or instruction values. No new Codex task, native executable unchanged.

## 2026-12-30 13:20 UTC — actual lower LCD-window PC categories

[Run 52757000071](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52757000071) passed, original image and RGB intact, 16 accepted blocks. The two fixed lower display-adjacent code PCs resolve to RAM at both 495.578 and 540.751ms snapshots. Neither maps to CFI. Comparing the observed earlier single-instruction TB entries against both snapshots (not asserting uninterrupted mapping), actual counts:

| Window | First high | First RAM | Second high | Second RAM |
|--:|--:|--:|--:|--:|
|2048|709|1335|709|1339|
|8192|6391|1797|4672|3520|
|32768|30948|1816|26041|6727|

Four rejected entries in each first window, none in second. No low CFI-mirror entries in these sampled windows. This explains why flash-only static instruction decoding cannot reconstruct the continuous path; it does not identify an invalid operation. No runtime memory read or dump. Next opt-in native diagnostic build 0.122 adds only attempted CALL/RET category markers in the lower address range, no PC/target/operand/raw values or guest semantics; synthetic RAM-only CALL/RET fixture first. The marker must be attributed cautiously to an actual trace entry and is not a retired operation. Do not run the original image on it before verified synthetic success. No new Codex task.

## 2026-12-30 13:30 UTC — 0.122 native synthetic fixture succeeds

[Build and smoke 52758783510](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52758783510) both succeeded, artifact 18244317029 (0.122 Windows x64, verifies checksum). RAM-only fixture: 12/12 native one-instruction dispatches with no rejected entries, all six expected attempted CALL/RET category markers. No original image used by the build. New C55 focus run will use this verified native binary and explicitly enable category-only marker; it accepts only markers adjacent to valid low-address execution records, counts only fixed CALL/RET categories in bounded 2048/8192/32768 LCD C/D windows. Unassociated markers and capacity are tracked, no values or targets, no guest change. An attempted marker is not retired instruction or reliable call stack. Same known raster/hash and 16 accepted pages required. C55 result pending.

## 2026-12-30 13:40 UTC — first 0.122 original C55 run

[Run 52760469103](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52760469103) passed, exact original unchanged, known readable Wrong Software RGB, 16 blocks, no host error. 510 adjacent category markers associated, 154 unassociated (may include before trace start), no cap. In each of the three requested windows before first C/D in either raster, the only associated low-address control class was RETS. Counts first vs second: 2048: 10/10; 8192: 13/18; 32768: 13/27. Thus actual modeled execution contained attempted far returns from low code, not a full stack or causal link. This suggests a narrow follow-up comparing only observed high ordinary-flash direct CALLS entry to snapshot-compatible RAM and corresponding marked RETS next-high continuation. No raw instructions, PC/target values, stack or memory contents published, no guest change. Synthetic endpoint pairing and interrupt-gap negative control first; 0.122 native unchanged.

## 2026-12-30 13:50 UTC — direct RAM entry and return endpoint test

[Run 52762014240](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52762014240) passed, unchanged original/reference raster. 514 associated, 149 unassociated runtime categories, no cap; same RETS counts in all earlier windows. In 8192/32768 pre-C/D histories, all 13/13 and 18/27 marked RETS-to-high transitions had no matching same-window candidate direct high-to-RAM CALLS; no such direct CALLS candidate observed. The matching procedure terminates across interrupts/rejected records. This is not proof that no caller exists, only that the tested direct mechanism does not explain these endpoint observations. Next independent possibility is an intermediate jump/trampoline; classify only the original first-opcode category at an actual high-to-snapshot-RAM adjacent crossing, distinguish IRQ/RETS and validate direct destination privately when applicable. No raw values/targets or firmware changes.

## 2026-12-30 13:55 UTC — observed entry class at the RAM boundary

[Run 52763651892](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52763651892) passed unchanged original/reference raster, all 16 blocks. No direct CALLS or JMPS candidates at these high-to-RAM boundaries. In 32768 preceding C/D entries, first raster incoming 20 interrupt markers + 13 original-image RETS-class candidates; outgoing 22 other/unobserved +13 native marked RETS. Second incoming19 interrupt +27 RETS-class candidates; outgoing19 other/unobserved +27 marked RETS. The shorter8192 window has first1 interrupt/13 RETS and second11 interrupt/17 RETS; marked outgoing13/18. Static high opcode class is not runtime fetch proof, low markers are attempted instructions, and two sampled topologies are not continuous. These observations are compatible with a return-based context exchange or other execution pattern, not proof of scheduler behavior or root cause. Next structural test compares complete observed high-RETS → RAM-only → marked-RETS-to-high intervals, excludes interposed IRQ/rejected entries, only aggregate sequence overlap/recurrence, no raw code or stack. User informed of result.

## 2026-12-30 14:00 UTC — complete RAM-return interval sequence coverage

[Run 52764595791](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52764595791) passed unchanged original/reference raster. In both equal32768 pre-C/D windows all high-original RETS-class entry candidates had a snapshot-compatible RAM sequence terminating at a native marked RETS-to-high exit without observed IRQ or rejected entry. First raster: 13 intervals, one PC-sequence type, length138 every time. Second: 27 intervals, three types, length138–375; same first type 13 times and two additional sequence types totalling14 instances. Only exact sequence equality, no code/data/targets exported; not instruction retirement, context restoration, or proof either new type selected the text. Next check exact recurrence of the two second-only candidate types in the already captured early trace, divided by actual LCD phase markers, to reject coincidental periodic path differences. No new native build or guest modification.

## 2026-12-30 14:10 UTC — two extra RAM intervals occur only between rasters in this trace

[Run 52765384272](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52765384272) passed, same original and real error raster. Exact recurrence within the captured early trace: 291-entry candidate four times, 375-entry candidate ten times; all fourteen between the two observed raster transfers, no exact endpoint-validated occurrence in other phases. This is bounded evidence of different execution before the message, not proof these paths select it. Independent alternative hypothesis: ordinary NOR programming already known to occur largely between the two rasters; code can execute from RAM while array mode changes. Test actual same-run temporal overlap with *ordinary* NOR buffer setup/submit/complete events, without enabling raw CFI/MMIO debug channels. New 0.123 opt-in fixed category-only log (timestamps and failure boolean only), synthetic dummy ordinary NOR buffer programming first; no protected data or guest changes. Build pending. No new Codex task.

## 2026-12-30 14:20 UTC — 0.123 ordinary NOR lifecycle fixture green

[Build and all synthetic Windows smoke 52767266887](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52767266887) passed: independent erased dummy array ordinary buffered programming verified, backend image unchanged, fixed setup→submit→complete markers in order with no failure; RAM CALL/RET fixture retained. Artifact18246394952, Windows0.123. No original image used in the build. Next exact C55 focus validates native fixtures first, then same original hash and reference frames; enables separate fixed NOR markers only in LCD profile without raw CFI debug. Parser associates event categories to ordinal history and counts events inside complete candidate RAM intervals; same-run temporal association, not operand provenance or cause. User informed synthetic success, original 0.123 result pending.

## 2026-12-30 14:30 UTC — no ordinary NOR event inside the extra RAM intervals; documented hardware fix candidate

[Run 52768908605](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52768908605) passed 0.123 exact original and same RGB, 16 blocks. All 62 ordinary setup/submit/complete events recorded, zero failures. Neither the four 291-entry nor ten 375-entry complete candidate RAM intervals contains an ordinary lifecycle event marker. This rules out the measured direct overlap, not all NOR dependency. No further repetition of the trace counters.

Independent manufacturer audit: [Intel J3A datasheet 290667-011 §4.1, PDF page 19](https://web.mit.edu/6.111/www/s2004/NEWKIT/datasheets/28F128J3A.pdf#page=19) documents that Read Array is not recognized while unsuspended WSM program/erase is active. Pinned [native generic Intel busy handler](https://github.com/siemens-mobile-hacks/qemu-pmb887x/blob/09e814446e3298949f6344800fcb4058496d7aed/hw/block/cfi-flash/intel.c) instead sets array mode (comment cites L18). 0.124 adds a narrowly scoped documented correction for the already selected J3A 0x0089/0x0017 model only: ignore Read Array during actual busy, preserve mode. Normal and suspended paths unaffected; no protected values, guest or forced condition. Synthetic dummy-buffer test checks status persists during busy despite FF, then explicit array read after completion returns actual programmed word. Build pending; original C55 dependency not proved, do not claim menu. User requires authentic screen and fewer repetitive diagnostics.

## 2026-12-30 14:40 UTC — 0.124 hardware conformity build verified

[Build/smoke 52770782239](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52770782239) both succeed. Native independent dummy ordinary NOR fixture reports busy_read_array_ignored=true, ordinary_buffer_fixture_verified=true, fixed_ordinary_nor_categories_verified=true. Artifact18249154158. Genuine J3A public command behavior corrected; C55 dependency not established. One original acceptance run now uses 0.124 normal execution (no one-insn trace), exact unchanged firmware, screen-only public safe hash/geometry/OCR and CC7, later samples if device stays running. No requirement to reproduce Wrong Software, since desired result is a real changed working screen. No raw image/logs or prior error assertion. Native result pending.

## 2026-12-30 14:50 UTC — screen-first 0.124 result

[Run 52772452494](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52772452494) passed, exact original unchanged. Actual 101×64 screen: blank at495.16ms; complete known Wrong Software RGB at546.01–546.47ms and every later available capture including2519.74–2523.83ms. 1632 accepted display bytes; process exited0, no host error. Earlier capture timing varies with instrumentation; no new working screen or evidence of a later menu. The documented J3A busy Read Array behavior is corrected but did not remove this error. No repeated run.

Independent references: original [Siemens A55/C55 control diagram, PDF page20](https://firmware.center/firmware/Siemens/A55%20%28Piranha%29/Service%20Docs/Manual_L25e_A55_C55_V12.pdf#page=20) labels flash as 64Mbit Strata (family corroboration, exact revision not established). Original [C55/2128 Level2 service manual §11](https://www.lost-manuals.com/pdf/siemens--c55-2128--service--ID1167.pdf#page=17) distinguishes common firmware/language group and separate customer-specific initialization in another memory area. Neither proves which check fails; the archived ordinary fullflash has not been independently shown to boot on a real C55. New upstream [egold-dev fad62f68](https://github.com/siemens-mobile-hacks/egold-dev/commit/fad62f68c7d44467e6309882af94884cc8369212) adds AMD NOR C60 tests and three SCXT/PUSH SP cases. The latter agree with the pinned C166 implementation already integrated (SCXT source word before push except SP after, PUSH SP stores prior value); no new correction justified, and C60 AMD descriptors not transferred to C55. No original FW24 LG1 vendor updater independently verified. A different verified bootable test image of the same model/version could distinguish reference-image faults from emulation, but no new firmware obtained or executed without user's explicit scope approval.


## 2026-12-30 16:03 UTC — independent ordinary J3A buffer geometry correction (0.125)

User authorized continuing C55 hardware research rather than waiting for upstream updates. [Intel 290667-011 Table 4 note 10 and §5.2, pp.18,23](https://web.mit.edu/6.111/www/s2004/NEWKIT/datasheets/28F128J3A.pdf#page=23) specify a 16-word x16 buffer and restrict subsequent data addresses to the range declared by the first data address and count. The generic Intel implementation only checked the erase-block range and allocated the full count field. New scoped ordinary J3A correction [ab515419](https://github.com/jeka1202/qemu-siemens-web/commit/ab5154199b711e6ffc41126b14493dedd48e897d) rejects counts greater than sixteen words, and out-of-window data via the normal sequence-error path, without changing guest image, protection state or other device models. Synthetic erased dummy test [06f5859a](https://github.com/jeka1202/qemu-siemens-web/commit/06f5859a24e6efcd48cd7cef5390b8045244f675) checks both rejected sequences and normal two-word programming/read-only backing. [Windows build 52786939764](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52786939764) in progress. This is a device-conformity correction, not yet a demonstrated cause of Wrong Software. After green build, one screen-first original C55 acceptance, no repeated trace counts.


## 2026-12-30 16:10 UTC — 0.125 compiled and confirmed

[Windows build and hardware smoke 52786939764](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52786939764) succeeded. New ordinary buffer bounds fixture passed; legal two-word write, out-of-window and oversized sequences, and read-only file invariance confirmed on independent synthetic data, with previous busy and ordinary write fixture retained. Artifact 18256855385. [Original screen-first acceptance 52788437280](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52788437280) in progress with the exact unchanged C55 reference SHA. No new visible result claimed yet.


## 2026-12-30 16:20 UTC — original 0.125 acceptance

[Run 52788437280](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52788437280) succeeded, exact C55 image unchanged, blank at 495.20ms, known real Wrong Software RGB at 551.54–552.68ms and every subsequent available sample including 2527.90–2531.92ms. 1632 accepted LCD bytes, natural exit 0, no host error. No menu. The documented J3A buffer bounds correction did not remove the error; don't repeat the same run or infer causality from opposite timing. Continue only documented ordinary device-model discrepancies.


Independent hardware source review: located the [Infineon C166S V1 subsystem manufacturer manual](https://dtsheet.com/doc/1625428/c166s-v1-subsystem-user-manual) and compared its general context/memory descriptions to the pinned C166 and EBU sources. V1 is a better architectural reference than V2 but generic reset-map details do not establish PMB7850 product-specific decode; previous actual IC41 observations already confirm context restoration. No new confirmed runtime defect here. The [Siemens A52/A55/C55 IFX repair manual](https://www.scribd.com/document/386031727/Siemens-A56) lists the same D361 part L36145-J4682-Y43 across HIT/IFX, and [manufacturer A60/C60 parts list](https://firmware.center/firmware/Siemens/MC60%20%28Maguro%29/Service%20Docs/Manual_L25e_A60_C60_C61_MC60_V2.pdf#page=4) identifies that part as D0950 Salzburg. Secondary repair listings also mention a D0955, but do not establish the original C55 hardware variant or 0x2D/0x2E semantics. No datasheet for these missing registers verified. Do not invent chip ID or register values. No new build based on these uncertain leads.
