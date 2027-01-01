#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in M58LW064D STS output and synthetic CAPCOM CC6 input route.

ST datasheet pp10,16–17: open-drain Ready/Busy default, B8 config
00 ready/busy, 01 erase-complete pulse, 02 program-complete pulse,
03 both; typical pulse 250 ns. No forced interrupt, changed flash data,
or changes to protected/validation operations. The optional board net
models the candidate T11/KP1/CC06IOB route; exact PMB7850 mux unconfirmed.
No existing board connects the candidate input unless explicitly configured.
"""
from pathlib import Path
import sys

def apply(root):
    def edit(name,a,b):
        p=root/name
        s=p.read_text()
        assert s.count(a)==1,(name,a,s.count(a))
        p.write_text(s.replace(a,b,1))
    h="hw/block/cfi-flash/cfi-flash.h"
    f="hw/block/cfi-flash/cfi-flash.c"
    o="hw/block/cfi-flash/operation.c"
    i="hw/block/cfi-flash/intel.c"
    edit(h,"    bool writable;","""    bool writable;
    bool st_sts_enabled;
    bool st_sts_low;
    uint8_t st_sts_mode;
    qemu_irq st_sts;
    QEMUTimer *st_sts_pulse;""")
    edit(h,"void cfi_flash_reset_chip(CFIFlashState *flash, bool is_power_loss);",r"""void cfi_flash_reset_chip(CFIFlashState *flash, bool is_power_loss);
void cfi_flash_sts_sync(CFIFlashState *flash);
void cfi_flash_sts_complete(CFIFlashState *flash, bool erase);
void cfi_flash_sts_configure(CFIFlashState *flash, uint8_t mode);""")
    edit(f,'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "hw/core/pin-net.h"\n#include "qemu/log.h"')
    edit(f,"static void cfi_flash_realize(DeviceState *dev, Error **errp) {",r'''
static void cfi_flash_sts_drive(CFIFlashState *flash, bool low) {
    if (!flash->st_sts_enabled || low == flash->st_sts_low) return;
    flash->st_sts_low = low;
    qemu_set_irq(flash->st_sts, low ? PIN_NET_LOW : PIN_NET_RELEASED);
    if (!g_strcmp0(g_getenv("EGOLD_C55_CC6_OBSERVE"),"1"))
        qemu_log_mask(LOG_GUEST_ERROR, "egold-sts-transition %s\n",low?"asserted":"released");
}
static void cfi_flash_sts_pulse_end(void *opaque) {
    cfi_flash_sts_drive(opaque, false);
}
void cfi_flash_sts_sync(CFIFlashState *flash) {
    if (flash->st_sts_enabled && flash->st_sts_mode == 0)
        cfi_flash_sts_drive(flash, cfi_flash_find_busy_part(flash) != NULL);
}
void cfi_flash_sts_complete(CFIFlashState *flash, bool erase) {
    if (!flash->st_sts_enabled) return;
    if (flash->st_sts_mode == 0) {
        cfi_flash_sts_sync(flash);
    } else if (flash->st_sts_mode & (erase ? 1 : 2)) {
        cfi_flash_sts_drive(flash,true);
        timer_mod(flash->st_sts_pulse,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+250);
    }
}
void cfi_flash_sts_configure(CFIFlashState *flash, uint8_t mode) {
    if (!flash->st_sts_enabled) return;
    timer_del(flash->st_sts_pulse);
    flash->st_sts_mode = mode;
    if (mode==0) cfi_flash_sts_sync(flash);
    else cfi_flash_sts_drive(flash,false);
}
static void cfi_flash_realize(DeviceState *dev, Error **errp) {''')
    edit(f,"    flash->chip = chip;\n    if (flash->hex_pri && !cfi_flash_replace_pri(flash))","""    flash->chip = chip;
    if (flash->st_sts_enabled) {
        if (flash->vid != 0x0020 || flash->pid[0] != 0x0017) {
            error_setg(errp,"st-sts is only supported for the M58LW064D candidate");
            return;
        }
        flash->st_sts_pulse = timer_new_ns(QEMU_CLOCK_VIRTUAL,cfi_flash_sts_pulse_end,flash);
    }
    if (flash->hex_pri && !cfi_flash_replace_pri(flash))""")
    edit(f,"    flash->cmdset->reset(flash, is_power_loss);","    flash->cmdset->reset(flash, is_power_loss);\n    cfi_flash_sts_configure(flash,0);")
    edit(f,'    DEFINE_PROP_BOOL("dyb-protected", CFIFlashState, dyb_protected, false),',
        '    DEFINE_PROP_BOOL("dyb-protected", CFIFlashState, dyb_protected, false),\n    DEFINE_PROP_BOOL("st-sts", CFIFlashState, st_sts_enabled, false),')
    edit(f,"static void cfi_flash_instance_init(Object *obj)\n{",r'''static void cfi_flash_instance_init(Object *obj)
{
    CFIFlashState *flash = CFI_FLASH(obj);
    qdev_init_gpio_out_named(DEVICE(obj), &flash->st_sts, "STS", 1);''')
    # Real operation transitions; do not generate a ready edge when only
    # the host reports a command setup or when an active operation hangs.
    edit(o,"    p->active = op;\n    p->is_suspending = false;",
        "    p->active = op;\n    p->is_suspending = false;\n    cfi_flash_sts_sync(p->flash);")
    edit(o,"    cfi_operation_clear(p->active);\n    p->active = NULL;",
        "    cfi_operation_clear(p->active);\n    p->active = NULL;\n    cfi_flash_sts_sync(p->flash);")
    edit(o,"        flash->cmdset->operation_suspended(p, op);\n        return;",
        "        flash->cmdset->operation_suspended(p, op);\n        cfi_flash_sts_sync(flash);\n        return;")
    edit(o,"    flash->cmdset->operation_finished(p, op, is_failed);",
        "    flash->cmdset->operation_finished(p, op, is_failed);\n    cfi_flash_sts_complete(flash, op==&p->erase);")
    # Keep the reset and command flow otherwise intact. B8 is ST-only
    # and accepted only if the actual controller is idle, not suspended.
    edit(i,"    bool valid_command = false;",r'''    bool valid_command = false;
    if (p->flash->st_sts_enabled && size==2) {
        bool configuring = ip->wcycle==1 && ip->cmd==0xb8;
        bool setup = ip->wcycle==0 && (value&0xff)==0xb8;
        if (configuring || setup) {
            bool unfinished=false;
            for (uint32_t n=0;n<p->flash->parts_n;n++)
                unfinished |= cfi_flash_has_unfinished_operation(p->flash->parts[n]);
            if (unfinished) return;
            if (setup) {
                ip->cmd=0xb8; ip->wcycle=1;
            } else {
                ip->wcycle=0; ip->cmd=CFI_INTEL_CMD_READ_STATUS_REGISTER;
                if ((value&0xff)<=3) {
                    cfi_flash_sts_configure(p->flash,value&0xff);
                    if (!g_strcmp0(g_getenv("EGOLD_C55_CC6_OBSERVE"),"1"))
                        qemu_log_mask(LOG_GUEST_ERROR,"egold-sts-configured\n");
                } else {
                    ip->status |= CFI_INTEL_STATUS_SEQUENCE_ERROR;
                }
                ip->status |= CFI_INTEL_STATUS_READY;
            }
            p->read_array=false;
            return;
        }
    }''')
    edit(i,'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"')
    edit("hw/ifx/capcom/capcom-kernel.c",
         '    qdev_init_gpio_in_named(dev, capcom_input_cc6_handler, "CC6", 1);',
         '    qdev_init_gpio_in_named(dev, capcom_input_cc6_handler, "CC6", 1);\n'
         '    qdev_init_gpio_in_named(dev, capcom_input_cc6_handler, "CC6B_CANDIDATE_IN", 1);')
    edit("hw/ifx16/soc/chips.c","static const C166ChipDedicatedPin pmb7850_dedicated_pins[] = {",r'''static const C166ChipDedicatedPin pmb7850_dedicated_pins[] = {
    /* Explicit experimental net endpoint only; no implicit board route. */
    { "CAPCOM1_CC6B_CANDIDATE", "CAPCOM1", "CC6B_CANDIDATE_IN" },''')

if __name__=="__main__":apply(Path(sys.argv[1]))
