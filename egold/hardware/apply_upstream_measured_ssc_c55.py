#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Board-side adapter for upstream PMB7850 measured SSC and DSP trial.

Upstream 45ac8210 (native C166/MCS/TPU/SSC/clock implementation) remains
intact. Reuse only local PCF8812, polled keypad and ST
signature metadata needed for the existing candidate C55 board profile.
This is a newer measured hardware candidate, NOT a DSP-only A/B: the upstream peripheral implementation and
board adapter differ. No native local mailbox/DSP patches are applied.
"""
from pathlib import Path
import sys,shutil,runpy
root=Path(sys.argv[1]);board=Path(sys.argv[2])
egold=Path(__file__).resolve().parent.parent
def edit(path,a,b):
    p=root/path;s=p.read_text()
    assert s.count(a)==1,(path,a,s.count(a))
    p.write_text(s.replace(a,b,1))
def append(path,s):
    p=root/path;p.write_text(p.read_text()+s)
def copy(name,path):
    p=root/path;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(egold/name,p)
chips="hw/ifx16/soc/chips.c"
a="static const C166ChipModule pmb7850_modules[] = {"
edit(chips,a,r'''static const C166ChipMmio pmb7850_keypad_mmio[] = {
    { 0x1a, 0xEF1A }, { 0x1c, 0xEF1C },
};
'''+a+r'''
    { "KEYPAD", "pmb7850-keypad", 0xA801, 16, "", pmb7850_keypad_mmio, ARRAY_SIZE(pmb7850_keypad_mmio), NULL, 0 },''')
a="static const C166ChipPad pmb7850_pads[] = {"
p=root/chips;s=p.read_text()
start=s.index(a);end=s.index("};",start);pads=s[start:end]
extra=("P3_11","P4_2","P7_5","P7_6","P7_7","P7_12","P8_14")
add="".join(f'\n    {{ "{x}" }},' for x in extra if f'"{x}"' not in pads)
edit(chips,a,a+add)
a="static const C166ChipDedicatedPin pmb7850_dedicated_pins[] = {"
edit(chips,a,a+r'''
    { "SSC_SCLK", "SSC", "SCLK" },
    { "SSC_MTSR", "SSC", "MTSR" },''')
a="  'cgu/cgu.c', 'cgu/regs.c',"
edit("hw/ifx16/meson.build",a,a+"\n  'keypad/pmb7850_keypad.c',")
copy("keypad/pmb7850_keypad.c","hw/ifx16/keypad/pmb7850_keypad.c")
copy("lcd/pcf8812.c","hw/lcd/pcf8812/pcf8812.c")
edit("hw/ifx16/Kconfig","    select UART_BUS","    select UART_BUS\n    select PCF8812")
append("hw/lcd/Kconfig","\nconfig PCF8812\n    bool\n    select LCD\n")
append("hw/lcd/meson.build","\nsystem_ss.add(when: 'CONFIG_PCF8812', if_true: files('pcf8812/pcf8812.c'))\n")
# Preserve the measured upstream SSC timing, FIFOs, IRQ and CGU divider.
# The earlier C55 adapter used external transmit even in half-duplex
# loopback. Retain that explicit board-only candidate, not a measured
# assertion about every PMB7850 or C60; echo semantics remain unchanged.
ssc="hw/ifx/ssc/ssc-kernel.c"
edit(ssc,"    if ((p->con & SSC_CON_LB)) {\n        received = p->tx_data;\n    } else {",r'''    bool loopback=(p->con & SSC_CON_LB)!=0;
    bool board_half_duplex=loopback && (p->bits==8 || p->bits==16) &&
        g_strcmp0(g_getenv("EGOLD_SSC_HALF_DUPLEX_TX"),"1")==0;
    if(loopback && !board_half_duplex) {
        received=p->tx_data;
    } else {''')
edit(ssc,"    ssc_receive_word(p, received & p->mask);",
     "    if(board_half_duplex)received=p->tx_data;\n    ssc_receive_word(p, received & p->mask);")
a="uint32_t ssi_transfer(SSIBus *bus, uint32_t val);"
edit("include/hw/ssi/ssi.h",a,r'''#define SSI_FRAMED_WORD(bits, value) (0x80000000u | ((uint32_t)(bits) << 16) | ((value) & 0xffffu))
#define SSI_IS_FRAMED_WORD(value) ((value) & 0x80000000u)
'''+a)
a="    return lcd->selected ? lcd_transfer_word(lcd, data) : 0;"
edit("hw/lcd/lcd.c",a,r'''    if (SSI_IS_FRAMED_WORD(data) && object_dynamic_cast(OBJECT(lcd), "pcf8812"))
        return 0; /* no 12-bit pixel mode on this monochrome panel */
'''+a)
# Read-only virtual clock marker for deterministic power hold; raw HMP
# register text remains inside the runner, never published.
cpu="target/c166/cpu.c"
edit(cpu,'#include "qemu/qemu-print.h"','#include "qemu/qemu-print.h"\n#include "qemu/timer.h"')
a='static void c166_cpu_dump_state(CPUState *cs, FILE *f, int _flags) {\n    CPUC166State *env = cpu_env(cs);'
edit(cpu,a,a+r'''
    qemu_fprintf(f,"EGOLD_UPSTREAM_CLOCK ns=%" PRId64 "\n",qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
''')
# Reuse ST device metadata and its narrow opt-in x16 signature decode.
for name in ("apply_st_lw064d.py","apply_st_x16_signature.py"):
    runpy.run_path(str(egold/"nor"/name))["apply"](root)
# Separate C55-shaped board candidate based on latest upstream C60 wiring.
b=board.read_text()
def once(a,z):
    global b
    assert b.count(a)==1,(a,b.count(a))
    b=b.replace(a,z,1)
once('model = "C60"','model = "C55 candidate, upstream direct DSP"')
once('"A[0..22]" = "A[1..23]"','"A[0..21]" = "A[1..22]"')
once('props = { vid = 0x0001, pid = 0x227E, pid2 = 0x2212, pid3 = 0x2200 }','props = { vid = 0x0020, pid = 0x0017 }')
once('"A[0..19]" = "A[1..20]"','"A[0..17]" = "A[1..18]"')
once('props = { size = 0x200000 }','props = { size = 0x80000 }')
once('CS1 = "CS_SRAM"','CS2 = "CS_SRAM"')
once('[gpio.aliases]','[gpio.aliases]\nP3_11 = "LCD_CS"\nP4_2 = "LCD_RESET"\nP7_6 = "LCD_RS"')
b+=r'''
# Same candidate selector pulls and nominal LCD supplies as the local C55 trial.
P7_5 = 1
P7_7 = 1
P7_12 = 0
P8_14 = 0

[peripheral.LCD0]
type = "pcf8812"
pins = { SCLK = "SSC_SCLK", SDI = "SSC_MTSR", CD = "LCD_RS", CS = "LCD_CS", RESET = "LCD_RESET", VDDIO = "LCD_VDDIO:OUT", VCI = "LCD_VCI:OUT" }

[peripheral.LCD_VDDIO]
type = "voltage-source"
props = { voltage = 2900 }

[peripheral.LCD_VCI]
type = "voltage-source"
props = { voltage = 2650 }
'''
board.with_name("c55-upstream-direct-candidate.toml").write_text(b)
print("C55 candidate staged; measured upstream SSC/CGU and native MCS/DSP retained")
