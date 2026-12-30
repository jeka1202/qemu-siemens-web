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

[Run 52740980031](https://github.com/jeka1202/qemu-siemens-web/actions/runs/52740980031) passed, 438745 actual TB entries, same image, 67 common terminal TBs, no event-ring eviction. Last 512 entries before each first selected route had two SSC transfers only. In equal 2048-entry windows, first raster had 4 existing MMIO events, second had 18; both two SSC. At 8192 entries, both had 36 MMIO events, second alone had 9 observed XBUS CPU accesses (539.055–539.157ms), before candidate second route after SSC542.077ms. At 100000 TB second retained 27 XBUS events and ten separate-region NOR read category events, 531.018–533.954ms; earlier first anchor history only49494 entries, so not a comparable count. No raw register values or protected contents. The timing does not prove a dependency on DSP, NOR or another subsystem. Next parser-only distinction is direction/class of observed XBUS events and actual existing native mailbox callbacks in the same windows; no model or firmware modification.
