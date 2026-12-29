#!/usr/bin/env python3
"""Independent PCF8812 panel model and synthetic board fixture.
No claim that the fixture is the actual C55 wiring. Do not replace the
working C60 Epson board or stable S-Gold.
"""
import argparse
from pathlib import Path

def apply(root,board):
    p=root/"hw/lcd/Kconfig"
    p.write_text(p.read_text()+"\nconfig PCF8812\n    bool\n    select LCD\n")
    p=root/"hw/lcd/meson.build"
    p.write_text(p.read_text()+"\nsystem_ss.add(when: 'CONFIG_PCF8812', if_true: files('pcf8812/pcf8812.c'))\n")
    p=root/"hw/ifx16/Kconfig";s=p.read_text()
    anchor="    select S1D15G14"
    if s.count(anchor)!=1:raise RuntimeError("LCD Kconfig anchor missing")
    p.write_text(s.replace(anchor,anchor+"\n    select PCF8812",1))
    dst=root/"hw/lcd/pcf8812/pcf8812.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pcf8812.c").read_text())
    # Payload-free endpoint routing diagnostics, only for the candidate PCF.
    p=root/"hw/lcd/lcd.c";text=p.read_text()
    def once(old,new):
        nonlocal text
        if text.count(old)!=1:raise RuntimeError("LCD route observation anchor missing")
        text=text.replace(old,new,1)
    once('#include "qemu/error-report.h"','#include "qemu/error-report.h"\n#include "qemu/log.h"')
    once('''static void lcd_handle_cs(void *opaque, int _n, int level) {
    LCD(opaque)->selected = level == 0;
}''','''static void lcd_handle_cs(void *opaque, int _n, int level) {
    LCDState *lcd = LCD(opaque);
    bool selected = level == 0;
    if (lcd->selected != selected && object_dynamic_cast(OBJECT(lcd), "pcf8812"))
        qemu_log_mask(LOG_GUEST_ERROR, "egold-pcf8812-select selected=%u\\n", selected);
    lcd->selected = selected;
}''')
    once('''    lcd_set_cd(lcd, new_cd);''','''    lcd_set_cd(lcd, new_cd);
    if (object_dynamic_cast(OBJECT(lcd), "pcf8812"))
        qemu_log_mask(LOG_GUEST_ERROR, "egold-pcf8812-cd command=%u\\n", new_cd);''')
    once('''static uint32_t lcd_transfer(SSITarget *target, uint32_t data) {
    LCDState *lcd = LCD(OBJECT(target));''','''static void egold_pcf_route(LCDState *lcd, size_t count, unsigned framed) {
    if (object_dynamic_cast(OBJECT(lcd), "pcf8812"))
        qemu_log_mask(LOG_GUEST_ERROR, "egold-pcf8812-route selected=%u command=%u reset=%u framed=%u words=%zu\\n",
                      lcd->selected, lcd->cd, lcd->reset_active, framed, count);
}
static uint32_t lcd_transfer(SSITarget *target, uint32_t data) {
    LCDState *lcd = LCD(OBJECT(target));
    egold_pcf_route(lcd, 1, SSI_IS_FRAMED_WORD(data) ? 1 : 0);''')
    once('''static void lcd_transfer_block(SSITarget *target, const uint32_t *tx, uint32_t *rx, size_t count) {
    LCDState *lcd = LCD(OBJECT(target));''','''static void lcd_transfer_block(SSITarget *target, const uint32_t *tx, uint32_t *rx, size_t count) {
    LCDState *lcd = LCD(OBJECT(target));
    egold_pcf_route(lcd, count, 2);''')
    p.write_text(text)
    # Log real GPIO latch/direction/function at the model pin application,
    # so the stock C55 traffic can be correlated with public signal states.
    # No mapping guess, no guest payload and no pin is driven by this probe.
    p=root/"hw/ifx16/port/port.c";text=p.read_text()
    once('#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"')
    once('''    qemu_set_irq(p->first_functions[pin], function == 1);''','''    qemu_set_irq(p->first_functions[pin], function == 1);
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0)
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-gpio-state virtual_ns=%" PRId64 " port=%u bit=%u func=%u dir=%u level=%u\\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), index, bit, function,
            extract32(port->direction, bit, 1), extract32(port->data, bit, 1));''')
    p.write_text(text)
    source=board.with_name("siemens-c60-epson.toml").read_text()
    anchor='type = "s1d15g14"'
    if source.count(anchor)!=1:raise RuntimeError("Synthetic LCD fixture anchor missing")
    base=source.replace(anchor,'type = "pcf8812"',1)
    board.with_name("pcf8812-synthetic.toml").write_text(base)
    # P7.6 is an observed driven output correlated with actual SSC
    # completions on C55. This separate wiring candidate is not a
    # confirmed physical pin map, and never overrides the default board.
    p=root/"hw/ifx16/soc/chips.c";text=p.read_text()
    once('    { "P3_11" }, { "P4_2" }, { "P7_5" }, { "P7_7" }, { "P8_13" },',
         '    { "P3_11" }, { "P4_2" }, { "P7_5" }, { "P7_6" }, { "P7_7" }, { "P8_13" },')
    p.write_text(text)
    rs='P8_13 = "LCD_RS"'
    if base.count(rs)!=1 or 'P7_6 = ' in base:raise RuntimeError("RS candidate board anchor missing")
    board.with_name("pcf8812-p76-synthetic.toml").write_text(base.replace(rs,'P7_6 = "LCD_RS"',1))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);p.add_argument("board",type=Path);a=p.parse_args();apply(a.qemu,a.board)
