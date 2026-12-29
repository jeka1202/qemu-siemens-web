#!/usr/bin/env python3
"""Add experimental C60 Epson panel and SSC model. Original firmware selects
DisplayID 0x25 from P7.5/P7.7 pulls. CS=P3.11, CD=P8.13, RESET=P4.2
are traced from firmware. Logical serial clock/data nets represent the two
verified ALT0 outputs (physical assignment of their individual role TBD).
"""
from pathlib import Path
import argparse
def once(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b,1)
def apply(root,board):
    here=Path(__file__).parent
    c=root/"hw/ifx16/soc/chips.c";s=c.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    s=once(s,a,"""static const C166ChipMmio pmb7850_ssc_mmio[] = {
    { 0x00, 0xFFB2 }, { 0x02, 0xF0B4 },
    { 0x04, 0xF0B0 }, { 0x06, 0xF0B2 },
};
static const int pmb7850_ssc_irqs[] = { 45, 46, 47 };
"""+a+'\n    { "SSC", "pmb7850-ssc", "FSSC", pmb7850_ssc_mmio, ARRAY_SIZE(pmb7850_ssc_mmio), pmb7850_ssc_irqs, ARRAY_SIZE(pmb7850_ssc_irqs) },')
    a="static const C166ChipPad pmb7850_pads[] = {"
    s=once(s,a,a+"""
    { "P3_11" }, { "P4_2" }, { "P7_5" }, { "P7_7" }, { "P8_13" },""")
    a="static const C166ChipDedicatedPin pmb7850_dedicated_pins[] = {"
    s=once(s,a,a+"""
    { "SSC_SCLK", "SSC", "SCLK" },
    { "SSC_MTSR", "SSC", "MTSR" },""")
    c.write_text(s)
    m=root/"hw/ifx16/meson.build";s=m.read_text()
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    m.write_text(once(s,a,a+"\n  'ssc/pmb7850_ssc.c',"))
    dst=root/"hw/ifx16/ssc/pmb7850_ssc.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text((here/"pmb7850_ssc.c").read_text())
    c=root/"hw/ifx16/cgu/cgu.c";s=c.read_text()
    s=once(s,"    Clock *gpt;","    Clock *gpt;\n    Clock *ssc;\n    uint32_t ssc_clock_multiplier;\n    uint32_t ssc_field2_divisor;")
    a="    clock_update(p->gpt, p->mod_clk & CGU_MOD_CLK_GPT ? period : period * 4);"
    s=once(s,a,a+"""
    /* 0/1 follow the ASC clock-divider convention; 2/3 are
     * experimental SSC divider values, not measured PMB7850 timings. */
    uint32_t sel=(p->mod_clk & CGU_MOD_CLK_SSC)>>CGU_MOD_CLK_SSC_SHIFT;
    static const unsigned ssc_div[4]={2,1,4,8};
    /* PMB7850 product brief specifies 26 MHz reference and 52 MHz core PLL.
     * Keep the default oscillator sourcing; opt-in 2x SSC PLL is an
     * explicit hardware timing hypothesis, not a firmware bypass. */
    unsigned divisor = sel==2 ? MAX(p->ssc_field2_divisor,1) : ssc_div[sel];
    clock_update(p->ssc,period*divisor/MAX(p->ssc_clock_multiplier,1));""")
    a='    p->gpt = qdev_init_clock_out(dev, "FGPT");'
    s=once(s,a,a+'\n    p->ssc = qdev_init_clock_out(dev, "FSSC");')
    a='    DEFINE_PROP_UINT32("xtal", Pmb7850Cgu, xtal, 26000000),'
    s=once(s,a,a+'\n    DEFINE_PROP_UINT32("ssc-clock-multiplier", Pmb7850Cgu, ssc_clock_multiplier, 1),\n    DEFINE_PROP_UINT32("ssc-field2-divisor", Pmb7850Cgu, ssc_field2_divisor, 4),')
    a='    cgu_update(p);\n}\n\nstatic const Property cgu_properties[]'
    s=once(s,a,'''    if (p->ssc_clock_multiplier != 1 && p->ssc_clock_multiplier != 2) {
        error_setg(errp, "SSC clock multiplier must be 1 or 2");
        return;
    }
    if (p->ssc_field2_divisor != 2 && p->ssc_field2_divisor != 4) {
        error_setg(errp, "SSC field2 divisor must be 2 or 4");
        return;
    }
'''+a)
    c.write_text(s)
    k=root/"hw/ifx16/Kconfig";s=k.read_text()
    a="    select UART_BUS"
    k.write_text(once(s,a,a+"\n    select SSI\n    select S1D15G14"))
    k=root/"hw/lcd/Kconfig";s=k.read_text()
    k.write_text(s+"\nconfig S1D15G14\n    bool\n    select LCD\n")
    m=root/"hw/lcd/meson.build";s=m.read_text()
    m.write_text(s+"\nsystem_ss.add(when: 'CONFIG_S1D15G14', if_true: files('s1d15g14/s1d15g14.c'))\n")
    dst=root/"hw/lcd/s1d15g14/s1d15g14.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text((here/"s1d15g14.c").read_text())
    # Preserve exact serial frame widths on the emulator's internal SSI bus.
    # Ordinary upstream 8-bit transfers remain unchanged; only panels opting
    # into the callback consume a framed non-byte word.
    h=root/"include/hw/ssi/ssi.h";s=h.read_text()
    a="uint32_t ssi_transfer(SSIBus *bus, uint32_t val);"
    h.write_text(once(s,a,"""#define SSI_FRAMED_WORD(bits, value) (0x80000000u | ((uint32_t)(bits) << 16) | ((value) & 0xffffu))
#define SSI_IS_FRAMED_WORD(value) ((value) & 0x80000000u)
#define SSI_FRAMED_WIDTH(value) (((value) >> 16) & 0x1fu)
#define SSI_FRAMED_DATA(value) ((value) & 0xffffu)
"""+a))
    h=root/"include/hw/lcd/lcd.h";s=h.read_text()
    upstream_output="void lcd_set_output(LCDState *lcd, LCDOutput output);" in s
    if not upstream_output:
        s=once(s,"    bool invalidate;","    bool invalidate;\n    bool output_blank;")
    s=once(s,"    uint32_t (*on_read)(LCDState *, uint32_t);","    uint32_t (*on_read)(LCDState *, uint32_t);\n    void (*on_framed_ram_word)(LCDState *, uint32_t, unsigned);")
    a="void lcd_set_pixel_format(LCDState *lcd, LCDPixelFormat format);"
    s=once(s,a,a+"\nvoid lcd_set_output_blank(LCDState *lcd, bool blank);")
    h.write_text(s)
    c=root/"hw/lcd/lcd.c";s=c.read_text()
    a="    return lcd->selected ? lcd_transfer_word(lcd, data) : 0;" if upstream_output else "    return lcd->selected ? lcd_transfer_byte(lcd, data) : 0;"
    s=once(s,a,"""    if (SSI_IS_FRAMED_WORD(data)) {
        if (lcd->selected && lcd_is_writing_ram(lcd) && lcd->k->on_framed_ram_word) {
            lcd_drain_ram_queue(lcd);
            lcd->k->on_framed_ram_word(lcd, SSI_FRAMED_DATA(data), SSI_FRAMED_WIDTH(data));
        }
        return 0;
    }
"""+a)
    if upstream_output:
        a="static void lcd_update_source_surface(LCDState *lcd) {"
        s=once(s,a,"""void lcd_set_output_blank(LCDState *lcd, bool blank) {
    lcd_set_output(lcd, blank ? LCD_OUTPUT_OFF : LCD_OUTPUT_PICTURE);
}

"""+a)
    else:
        a="static void lcd_update_source_surface(LCDState *lcd) {"
        s=once(s,a,"""void lcd_set_output_blank(LCDState *lcd, bool blank) {
        if (lcd->output_blank != blank) {
            lcd->output_blank=blank;
            lcd_invalidate_full(lcd);
        }
    }

    """+a)
        a="    if (lcd->shadow_surface) {\n        lcd_transform_rect(lcd, &dirty);"
        s=once(s,a,"""    if (lcd->shadow_surface && lcd->output_blank) {
            unsigned w=surface_width(lcd->shadow_surface), h=surface_height(lcd->shadow_surface);
            memset(lcd->shadow_buffer,0,w*h*4);
            qemu_console_update(lcd->console,0,0,w,h);
            return true;
        }
    """+a)
    c.write_text(s)
    # Keep original test board unchanged, add separate Epson board profile.
    b=board.read_text()
    a="[gpio.aliases]"
    b=once(b,a,a+"""
P3_11 = "LCD_CS"
P4_2 = "LCD_RESET"
P8_13 = "LCD_RS"
""")
    assert "[gpio.inputs]" in b
    b += """
# C60 original firmware LCD selector at 83A080..83A0BE: 0x25 Epson.
P7_5 = 1
P7_7 = 1

[peripheral.LCD0]
type = "s1d15g14"
pins = { SCLK = "SSC_SCLK", SDI = "SSC_MTSR", CD = "LCD_RS", CS = "LCD_CS", RESET = "LCD_RESET" }
"""
    if "power_input_init(&lcd->vddio" in c.read_text():
        # Native upstream LCD refuses transfers without its two supply inputs.
        # Board fixture uses the documented nominal supplies, not a software
        # override: A55/C55 L2.5e pp44/47, A60/C60/MC60 L2.5e pp54/57.
        # D0950 voltage sequencing itself is not yet implemented.
        a='pins = { SCLK = "SSC_SCLK", SDI = "SSC_MTSR", CD = "LCD_RS", CS = "LCD_CS", RESET = "LCD_RESET" }'
        b=once(b,a,'pins = { SCLK = "SSC_SCLK", SDI = "SSC_MTSR", CD = "LCD_RS", CS = "LCD_CS", RESET = "LCD_RESET", VDDIO = "LCD_VDDIO:OUT", VCI = "LCD_VCI:OUT" }')
        b += """
# Nominal rails for the experimental panel fixture.
[peripheral.LCD_VDDIO]
type = "voltage-source"
props = { voltage = 2900 }

[peripheral.LCD_VCI]
type = "voltage-source"
props = { voltage = 2650 }
"""
    board.with_name("siemens-c60-epson.toml").write_text(b)
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("qemu",type=Path);ap.add_argument("board",type=Path)
    a=ap.parse_args();apply(a.qemu,a.board)
