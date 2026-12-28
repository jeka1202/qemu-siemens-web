#!/usr/bin/env python3
"""Experimental SCU external interrupt control for PMB7850.
Register fields in pinned upstream hw/ifx16/scu/regs.h; observed original
MC60 writes at F1C0, IC30 at FF94. Existing module was reset-only.
IRQ24..31 order follows existing IRQ24 and IC24..IC31 register order.
No physical EXI input routing, camera reply, or forced interrupt is added.
"""
from pathlib import Path
import sys
def once(s,a,b):
    assert s.count(a)==1, a
    return s.replace(a,b,1)
root=Path(sys.argv[1])
p=root/"hw/ifx16/scu/scu.c"
s=p.read_text()
s=once(s,"/* Only the reset pin is modelled, the registers read as zero. */",
"""/* EXICON/EXISEL edge selection subset; other SCU registers remain unimplemented. */""")
s=once(s,"    qemu_irq reset_request;","""    qemu_irq reset_request;
    uint16_t exicon, exisel;
    bool input[16]; /* A0..A7, B0..B7 */
""")
s=once(s,"""static uint32_t scu_read(Ifx16Module *_module, uint32_t _offset) {
    return 0;
}

static void scu_write(Ifx16Module *_module, uint32_t _offset, uint32_t _value) {
}
""","""static uint32_t scu_read(Ifx16Module *module, uint32_t offset) {
    C166Scu *p = C166_SCU(module);
    switch (offset) {
    case SCU_EXICON: return p->exicon;
    case SCU_EXISEL: return p->exisel;
    default: return 0;
    }
}

static void scu_write(Ifx16Module *module, uint32_t offset, uint32_t value) {
    C166Scu *p = C166_SCU(module);
    switch (offset) {
    case SCU_EXICON: p->exicon = value; break;
    case SCU_EXISEL: p->exisel = value; break;
    }
}

static bool scu_exi_level(C166Scu *p, unsigned n) {
    bool a = p->input[n], b = p->input[n + 8];
    switch ((p->exisel >> (2 * n)) & 3) {
    case 0: return a;
    case 1: return b;
    case 2: return a || b;
    default: return a && b;
    }
}

static void scu_handle_exi(void *opaque, int input, int level) {
    C166Scu *p = opaque;
    unsigned n = input & 7;
    bool before = scu_exi_level(p, n);
    p->input[input] = level > 0;
    bool after = scu_exi_level(p, n);
    unsigned edge = (p->exicon >> (2 * n)) & 3;
    if (before == after)
        return;
    /* EXI4..7 have rising/falling/both edge modes; upstream lists
     * only rising for EXI0..3. No fabricated input events. */
    if ((!before && after && (edge == 1 || (n >= 4 && edge == 3))) ||
        (before && !after && n >= 4 && (edge == 2 || edge == 3))) {
        qemu_irq_pulse(p->irqs[n]);
    }
}

static void scu_reset_hold(Object *obj, ResetType type) {
    C166Scu *p = C166_SCU(obj);
    p->exicon = p->exisel = 0;
    memset(p->input, 0, sizeof(p->input));
}
""")
s=once(s,'    qdev_init_gpio_in_named(dev, scu_handle_reset_pin, "RESET", 1);',
'''    qdev_init_gpio_in_named(dev, scu_handle_reset_pin, "RESET", 1);
    qdev_init_gpio_in_named(dev, scu_handle_exi, "EXI", 16);''')
s=once(s,"    mc->write = scu_write;","    mc->write = scu_write;\n    RESETTABLE_CLASS(oc)->phases.hold = scu_reset_hold;")
p.write_text(s)
p=root/"hw/ifx16/soc/chips.c"
s=p.read_text()
s=once(s,"static const int pmb7850_scu_irqs[] = { 24 };",
       "static const int pmb7850_scu_irqs[] = { 24, 25, 26, 27, 28, 29, 30, 31 };")
p.write_text(s)
