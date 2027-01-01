#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Wire PMB7850 ASC0 asynchronous TX activity to the native A030 DSP.

hwdb a928063a5 ip/ifx-dsp/INTERRUPTv2.cfg and egold-dev f9381964
unit/dsp/baseband.c identify two sticky requests after console output.
Their sub-frame timing is unknown. Opt in to a single latch point at
the existing USART send event. No serial or DSP payload crosses this wire.
"""
from pathlib import Path
import sys


def apply(root):
    def edit(path, anchor, replacement):
        target = root / path
        source = target.read_text()
        if source.count(anchor) != 1:
            raise RuntimeError(f"Unexpected ASC0/DSP integration point in {path}")
        target.write_text(source.replace(anchor, replacement, 1))

    uart = "hw/ifx/usart/"
    mb = "hw/ifx16/mailbox/"
    a = "    qemu_irq gpio_txd;"
    edit(uart + "usart-kernel.h", a, a + "\n    qemu_irq tx_activity;")
    a = '    s->clock = qdev_init_clock_in(dev, "clk", asc_update_clock, s, ClockUpdate);'
    edit(uart + "asc.c", a, a + '''
    qdev_init_gpio_out_named(dev, &s->parent_obj.tx_activity, "TX_ACTIVITY", 1);''')
    a = '#include "hw/core/qdev-properties.h"'
    edit(uart + "usart-kernel.c", a, a + '\n#include "hw/core/irq.h"')
    a = "            uart_bus_send(&p->uart, byte, baud, p->tx_frame_end_ns);"
    edit(uart + "usart-kernel.c", a, a + '''
            if (p->tx_activity) {
                qemu_irq_pulse(p->tx_activity);
            }''')
    a = "static const C166ChipWire pmb7850_wires[] = {"
    edit("hw/ifx16/soc/chips.c", a, a + '''
    { "ASC0", "TX_ACTIVITY", 0, "MAILBOX", "ASC0_TX", 0 },''')

    a = "    uint16_t flags, irq_flags[3], irq_enable[3], debug;"
    edit(mb + "pmb7850_dsp.h", a, a + '''
    bool asc0_link;
    uint16_t asc0_seen, asc0_pending;''')
    a = "void pmb7850_dsp_reset(PMB7850DSP *);"
    edit(mb + "pmb7850_dsp.h", a, a + '''
#define PMB7850_ASC0_EVENTS ((1u << 6) | (1u << 9))
void pmb7850_asc0_note(PMB7850DSP *s, unsigned kind);''')
    a = "static bool analog_observe_enabled(void){"
    edit(mb + "pmb7850_dsp.c", a, r'''/* First occurrence of each class over the process lifetime. */
void pmb7850_asc0_note(PMB7850DSP *s, unsigned kind)
{
    if (s->asc0_link && !(s->asc0_seen & (1u << kind))) {
        s->asc0_seen |= 1u << kind;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-asc0-dsp ns=%" PRId64 " kind=%u\n",
                      qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), kind);
    }
}

''' + a)
    a = "    memset(s->irq_flags,0,sizeof(s->irq_flags));"
    edit(mb + "pmb7850_dsp.c", a, a + "\n    s->asc0_pending = 0;")
    a = "        *v=((a-0xe501)&1)?s->irq_enable[n]:s->irq_flags[n];"
    edit(mb + "pmb7850_dsp.c", a, a + '''
        if (a == 0xe509 && s->asc0_pending) {
            pmb7850_asc0_note(s, 4);
        }''')
    a = "        case 1:s->irq_enable[n]=v;break;\n        case 2:s->irq_flags[n]&=~v;break;"
    edit(mb + "pmb7850_dsp.c", a, '''        case 1:
            s->irq_enable[n] = v;
            if (n == 2 && (v & PMB7850_ASC0_EVENTS)) {
                pmb7850_asc0_note(s, 6);
                if (s->asc0_pending & v) {
                    pmb7850_asc0_note(s, 3);
                }
            }
            break;
        case 2:
            s->irq_flags[n] &= ~v;
            if (n == 2 && (v & s->asc0_pending)) {
                pmb7850_asc0_note(s, 5);
                s->asc0_pending &= ~v;
            }
            break;''')

    a = "static void mbox_instance_init(Object *obj) {"
    edit(mb + "pmb7850_mailbox.c", a, '''static void mbox_asc0_tx(void *opaque, int line, int level)
{
    Pmb7850Mailbox *s = opaque;
    PMB7850DSP *d = s->oak.real;
    if (!level || !d || !d->asc0_link) {
        return;
    }
    pmb7850_asc0_note(d, 1);
    if (s->oak.control & 1) {
        pmb7850_asc0_note(d, 7);
        return;
    }
    /* Latch activity independently of masks. The normal core path
     * still arbitrates interrupts and accepts or defers them. */
    d->irq_flags[2] |= PMB7850_ASC0_EVENTS;
    d->asc0_pending |= PMB7850_ASC0_EVENTS;
    pmb7850_asc0_note(d, 2);
    if (d->irq_enable[2] & PMB7850_ASC0_EVENTS) {
        pmb7850_asc0_note(d, 3);
        pmb7850_oak_run(&s->oak);
    }
}

''' + a)
    a = '    qdev_init_gpio_out_named(DEVICE(obj),s->dsp_irq,"irq",3);'
    edit(mb + "pmb7850_mailbox.c", a, a + '''
    qdev_init_gpio_in_named(DEVICE(obj), mbox_asc0_tx, "ASC0_TX", 1);''')
    a = "        s->oak.real->host_irq_opaque=s;"
    edit(mb + "pmb7850_mailbox.c", a, a + '''
        s->oak.real->asc0_link = g_strcmp0(g_getenv("EGOLD_ASC0_DSP_ACTIVITY"), "1") == 0;
        pmb7850_asc0_note(s->oak.real, 0);''')


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
