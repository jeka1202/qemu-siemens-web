/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Philips PCF8812 monochrome serial LCD, product spec 2004-02-23,
 * sections 9-10. C55/A55 LPH7999-4 is a candidate panel based on
 * published physical hobbyist experiments; not yet a verified handset
 * board profile. Implement digital DDRAM and addressing, not analogue
 * LCD voltages or fabricated handset imagery. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "qemu/timer.h"
#include "hw/lcd/lcd.h"

#define TYPE_PCF8812 "pcf8812"
OBJECT_DECLARE_SIMPLE_TYPE(PCF8812State, PCF8812)

#define PCF_COLS 102
#define PCF_ROWS 65
#define PCF_PAGES 9

static const LCDGeometry geometry = {
    .width = 101, .height = 64, /* C55 visible area; controller DDRAM is larger. */
    .gram_width = PCF_COLS, .gram_height = PCF_ROWS,
};

struct PCF8812State {
    LCDState parent;
    uint8_t ram[PCF_PAGES][PCF_COLS];
    uint8_t x, page, display_mode;
    bool power_down, extended, vertical;
    uint64_t ram_bytes;
};

static uint32_t pixel(const PCF8812State *s, bool bit)
{
    bool dark = false;
    if (!s->power_down) {
        switch (s->display_mode) {
        case 1: dark = true; break; /* all segments */
        case 2: dark = bit; break;  /* normal */
        case 3: dark = !bit; break; /* inverse */
        default: break;           /* blank */
        }
    }
    return dark ? 0 : 0xFFFFFF;
}

static void draw_byte(LCDState *lcd, unsigned page, unsigned x)
{
    PCF8812State *s = PCF8812(lcd);
    if (!lcd->gram || page >= PCF_PAGES || x >= PCF_COLS)
        return;
    uint8_t data = s->ram[page][x];
    for (unsigned b = 0; b < 8; ++b) {
        unsigned y = page * 8 + b;
        if (y >= PCF_ROWS)
            break;
        /* PCF8812 product specification Fig. 4: MSB is top of each
         * 8-row bank. Bank 8 has only its LSB (Table 3, note 1). */
        unsigned bit = page == 8 ? 0 : 7 - b;
        lcd->gram[y * lcd->gram_width + x] = pixel(s, data & (1u << bit));
        if (x >= lcd->width || y >= lcd->height)
            continue;
        lcd->dirty.x1 = MIN(lcd->dirty.x1, x);
        lcd->dirty.x2 = MAX(lcd->dirty.x2, x);
        lcd->dirty.y1 = MIN(lcd->dirty.y1, y);
        lcd->dirty.y2 = MAX(lcd->dirty.y2, y);
    }
}

static void repaint(LCDState *lcd)
{
    for (unsigned p = 0; p < PCF_PAGES; ++p)
        for (unsigned x = 0; x < PCF_COLS; ++x)
            draw_byte(lcd, p, x);
    lcd->invalidate = true;
}

static void advance_addr(PCF8812State *s)
{
    if (s->vertical) {
        if (++s->page == PCF_PAGES) {
            s->page = 0;
            if (++s->x == PCF_COLS)
                s->x = 0;
        }
    } else {
        if (++s->x == PCF_COLS) {
            s->x = 0;
            if (++s->page == PCF_PAGES)
                s->page = 0;
        }
    }
}

static void write_bytes(LCDState *lcd, uint32_t tail, uint32_t head)
{
    PCF8812State *s = PCF8812(lcd);
    while (tail != head) {
        uint8_t data = lcd->ram_queue[tail++ % (64 * 1024)];
        s->ram[s->page][s->x] = s->page == 8 ? data & 1 : data;
        draw_byte(lcd, s->page, s->x);
        advance_addr(s);
        s->ram_bytes++;
    }
    qemu_log_mask(LOG_GUEST_ERROR, "egold-pcf8812-aggregate bytes=%" PRIu64 " virtual_ns=%" PRId64 "\n", s->ram_bytes, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
}

static void reset(LCDState *lcd)
{
    PCF8812State *s = PCF8812(lcd);
    /* DDRAM contents are not cleared by the physical RESET pin.
     * Zero-initialized virtual RAM is a deterministic initial fixture. */
    s->power_down = true;
    s->extended = false;
    s->vertical = false;
    s->x = s->page = s->display_mode = 0;
    s->ram_bytes = 0;
    qemu_log_mask(LOG_GUEST_ERROR, "egold-pcf8812-reset\n");
    lcd_set_pixel_format(lcd, LCD_PIXEL_FORMAT_RGB888);
    /* Base LCD allocates GRAM and the visible console surface here,
     * even for an unrotated panel. Without this, the default VGA-sized
     * placeholder stays black and PCF writes never reach the surface. */
    lcd_set_transform(lcd, false, false);
    repaint(lcd);
}

static int command(LCDState *lcd, uint32_t cmd)
{
    PCF8812State *s = PCF8812(lcd);
    if ((cmd & 0xF8) == 0x20) {
        bool old_pd = s->power_down;
        s->power_down = !!(cmd & 4);
        s->vertical = !!(cmd & 2);
        s->extended = !!(cmd & 1);
        if (old_pd != s->power_down)
            repaint(lcd);
        return 0;
    }
    if (s->extended) {
        /* Temperature coefficient, bias, voltage generator and VOP
         * affect analogue drive only; digital DDRAM remains unchanged. */
        if ((cmd & 0xFC) == 0x04 || (cmd & 0xF8) == 0x08 ||
            (cmd & 0xF8) == 0x10 || (cmd & 0x80))
            return 0;
    } else {
        if ((cmd & 0xF8) == 0x08) {
            s->display_mode = ((cmd >> 1) & 2) | (cmd & 1);
            repaint(lcd);
            return 0;
        }
        if ((cmd & 0xFE) == 0x10)
            return 0; /* analogue charge-pump range */
        if ((cmd & 0xF0) == 0x40 && (cmd & 0xF) < PCF_PAGES) {
            s->page = cmd & 0xF;
            return 0;
        }
        if ((cmd & 0x80) && (cmd & 0x7F) < PCF_COLS) {
            s->x = cmd & 0x7F;
            return 0;
        }
    }
    if (cmd == 0)
        return 0;
    qemu_log_mask(LOG_UNIMP, "pcf8812: unknown command %02x\n", cmd);
    return -1;
}

static void realize(LCDState *lcd, Error **errp)
{
    lcd->write_ram_bytes = write_bytes;
}

static void class_init(ObjectClass *oc, const void *unused)
{
    LCDClass *k = LCD_CLASS(oc);
    k->geometry = &geometry;
    k->cmd_width = k->param_width = 1;
    k->direct_data_write = true;
    k->cd_polarity = false; /* physical D/C LOW command */
    k->on_cmd = command;
    k->reset = reset;
    k->realize = realize;
}

static const TypeInfo type = {
    .name = TYPE_PCF8812, .parent = TYPE_LCD,
    .instance_size = sizeof(PCF8812State), .class_init = class_init,
};

static void register_type(void)
{
    type_register_static(&type);
}
type_init(register_type)
