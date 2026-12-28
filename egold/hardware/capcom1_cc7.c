/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PMB7850 CAPCOM1 bring-up: CC7 data register only.
 * Address FE8E is confirmed by hwdb; 16-bit RW with reset zero per
 * Infineon C167CR data sheet table 8. Capture, compare, timers and IRQs
 * are deliberately not modelled here.
 */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"

#define TYPE_PMB7850_CAPCOM1 "pmb7850-capcom1"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Capcom1, PMB7850_CAPCOM1)

struct Pmb7850Capcom1 {
    Ifx16Module parent_obj;
    uint16_t cc7;
};

static const DebugReg capcom1_reg[] = {
    { "CC7", 0, NULL, 0 },
};

static const DebugRegs capcom1_regs = {
    .regs = capcom1_reg,
    .count = ARRAY_SIZE(capcom1_reg),
    .reg_size = 2,
    .addr_digits = 4,
};

static uint32_t capcom1_read(Ifx16Module *module, uint32_t offset)
{
    Pmb7850Capcom1 *s = PMB7850_CAPCOM1(module);
    return offset == 0 ? s->cc7 : 0;
}

static void capcom1_write(Ifx16Module *module, uint32_t offset, uint32_t value)
{
    Pmb7850Capcom1 *s = PMB7850_CAPCOM1(module);
    if (offset == 0) {
        s->cc7 = value;
    }
}

static void capcom1_reset_hold(Object *obj, ResetType type)
{
    PMB7850_CAPCOM1(obj)->cc7 = 0;
}

static void capcom1_class_init(ObjectClass *oc, const void *data)
{
    Ifx16ModuleClass *mc = IFX16_MODULE_CLASS(oc);
    mc->regs = &capcom1_regs;
    mc->read = capcom1_read;
    mc->write = capcom1_write;
    RESETTABLE_CLASS(oc)->phases.hold = capcom1_reset_hold;
}

static const TypeInfo capcom1_type = {
    .name = TYPE_PMB7850_CAPCOM1,
    .parent = TYPE_IFX16_MODULE,
    .instance_size = sizeof(Pmb7850Capcom1),
    .class_init = capcom1_class_init,
};

static void capcom1_register_types(void)
{
    type_register_static(&capcom1_type);
}

type_init(capcom1_register_types)
