/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PMB7850 keypad input/output for the C60 6x4 wiring.
 * Register addresses and widths: egold-dev lib/gen/pmb7850_regs.h.
 * Siemens C60 service manual p59: KB0..5 outputs, KB6/7/8/9 inputs,
 * KB7 is ON/OFF. Original FW27 845166 compares low nibble to 0xF
 * for idle and 845486 compares to 0xD for red power key.
 * This is only polled power-key and output latch, not the complete
 * matrix/IRQ implementation. No automatic or fabricated keypress. */
#include "qemu/osdep.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_KEYPAD "pmb7850-keypad"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Keypad, PMB7850_KEYPAD)
enum { KBDINP=0x1a, KBDOUT=0x1c };
struct Pmb7850Keypad {
    Ifx16Module parent_obj;
    uint16_t output;
    bool power_key;
};
static const DebugReg reg[]={{"KBDINP",KBDINP,NULL,0},{"KBDOUT",KBDOUT,NULL,0}};
static const DebugRegs regs={.regs=reg,.count=ARRAY_SIZE(reg),.reg_size=2,.addr_digits=4};
static uint32_t keypad_read(Ifx16Module *module,uint32_t offset) {
    Pmb7850Keypad *s=PMB7850_KEYPAD(module);
    if (offset==KBDINP)return s->power_key?0x000d:0x000f;
    if (offset==KBDOUT)return s->output;
    return 0;
}
static void keypad_write(Ifx16Module *module,uint32_t offset,uint32_t value) {
    Pmb7850Keypad *s=PMB7850_KEYPAD(module);
    if (offset==KBDOUT)s->output=value&0x3f;
}
static bool get_power_key(Object *obj, Error **errp){return PMB7850_KEYPAD(obj)->power_key;}
static void set_power_key(Object *obj,bool value,Error **errp) {
    Pmb7850Keypad *s=PMB7850_KEYPAD(obj);
    s->power_key=value;
    DEBUG_LOG(&s->parent_obj.dbg,"KB7 power key %s\n",value?"pressed":"released");
}
static void keypad_init(Object *obj) {
    object_property_add_bool(obj,"power-key",get_power_key,set_power_key);
}
static void keypad_reset(Object *obj,ResetType type) {
    Pmb7850Keypad *s=PMB7850_KEYPAD(obj);
    s->output=0;
    /* Physical operator input remains held across hardware reset. */
}
static void keypad_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->read=keypad_read;mc->write=keypad_write;
    RESETTABLE_CLASS(oc)->phases.hold=keypad_reset;
}
static const TypeInfo keypad_type={.name=TYPE_PMB7850_KEYPAD,.parent=TYPE_IFX16_MODULE,.instance_size=sizeof(Pmb7850Keypad),.instance_init=keypad_init,.class_init=keypad_class_init};
static void keypad_register_types(void){type_register_static(&keypad_type);}
type_init(keypad_register_types)
