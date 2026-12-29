/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PMB7850 port control logic, documented FLASHIN F13E fields only.
 * Source: siemens-mobile-hacks/egold-dev generated pmb7850_regs.h
 * PCL_FLASHIN_WRITE_ENABLE_CS0=0x6, CS1=0x60.
 * Reset-zero and ordinary low-byte latch are candidate semantics;
 * no device-specific data, no bypass of flash protection. */
#include "qemu/osdep.h"
#include "hw/core/irq.h"
#include "hw/ifx16/mod.h"
#include "migration/vmstate.h"

#define TYPE_PMB7850_PCL "pmb7850-pcl"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Pcl, PMB7850_PCL)

struct Pmb7850Pcl {
    Ifx16Module parent_obj;
    uint8_t flashin;
    qemu_irq write_allowed[2];
};
static const DebugReg pcl_regs_array[] = { {"FLASHIN", 0, NULL, 0} };
static const DebugRegs pcl_regs = {
    .regs = pcl_regs_array, .count = ARRAY_SIZE(pcl_regs_array),
    .reg_size = 2, .addr_digits = 4,
};
static void pcl_drive(Pmb7850Pcl *s)
{
    qemu_set_irq(s->write_allowed[0], (s->flashin & 0x0f) == 0x06);
    qemu_set_irq(s->write_allowed[1], (s->flashin & 0xf0) == 0x60);
}
static uint32_t pcl_read(Ifx16Module *module, uint32_t offset)
{
    Pmb7850Pcl *s = PMB7850_PCL(module);
    return offset == 0 ? s->flashin : 0;
}
static void pcl_write(Ifx16Module *module, uint32_t offset, uint32_t value)
{
    Pmb7850Pcl *s = PMB7850_PCL(module);
    if (offset == 0) {
        s->flashin = value & 0xff;
        pcl_drive(s);
    }
}
static void pcl_init(Object *obj)
{
    Pmb7850Pcl *s = PMB7850_PCL(obj);
    qdev_init_gpio_out_named(DEVICE(obj), &s->write_allowed[0], "CS0_WRITE_ALLOWED", 1);
    qdev_init_gpio_out_named(DEVICE(obj), &s->write_allowed[1], "CS1_WRITE_ALLOWED", 1);
}
static void pcl_reset(Object *obj, ResetType type)
{
    Pmb7850Pcl *s = PMB7850_PCL(obj);
    s->flashin = 0;
    pcl_drive(s);
}
static int pcl_post_load(void *opaque, int version)
{
    pcl_drive(opaque);
    return 0;
}
static const VMStateDescription pcl_vmstate = {
    .name = TYPE_PMB7850_PCL,
    .version_id = 1, .minimum_version_id = 1,
    .post_load = pcl_post_load,
    .fields = (const VMStateField[]) {
        VMSTATE_UINT8(flashin, Pmb7850Pcl),
        VMSTATE_END_OF_LIST(),
    },
};
static void pcl_class_init(ObjectClass *oc, const void *unused)
{
    Ifx16ModuleClass *mc = IFX16_MODULE_CLASS(oc);
    mc->regs = &pcl_regs;
    mc->read = pcl_read;
    mc->write = pcl_write;
    RESETTABLE_CLASS(oc)->phases.hold = pcl_reset;
    DEVICE_CLASS(oc)->vmsd = &pcl_vmstate;
}
static const TypeInfo pcl_type = {
    .name = TYPE_PMB7850_PCL, .parent = TYPE_IFX16_MODULE,
    .instance_size = sizeof(Pmb7850Pcl), .instance_init = pcl_init,
    .class_init = pcl_class_init,
};
static void pcl_register_types(void) { type_register_static(&pcl_type); }
type_init(pcl_register_types)
