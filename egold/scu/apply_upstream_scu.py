#!/usr/bin/env python3
"""Backport upstream SCU external interrupts and protection, not bypasses.
Source is GPL-2.0-or-later from siemens-mobile-hacks/qemu-pmb887x,
060ce888aa17eaea00c69f9a8bcde0fffc52a80c
("ifx16: scu: model external interrupts and protection").
The build fetches that exact source. Retain earlier EXI connector API for
our synthetic fixtures, and connect actual EINIT to both WDT and SCU.
Do not add any fabricated passwords, guest data or register override.
"""
from pathlib import Path
import sys

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError(f"Missing or ambiguous anchor: {a}")
    return s.replace(a,b,1)

def apply(root,src):
    s=src.read_text()
    if not all(x in s for x in ("scu_execute_security_command","scu_end_of_init","scu_handle_input_a","scu_handle_input_b")):
        raise RuntimeError("Unexpected upstream SCU input")
    a="static void scu_init(Object *obj) {"
    s=once(s,a,"""/* Compatibility for the earlier experimental combined EXI connector. */
static void scu_handle_exi_compat(void *opaque, int n, int level)
{
    if (n < SCU_EXT_COUNT)
        scu_handle_input_a(opaque, n, level);
    else
        scu_handle_input_b(opaque, n - SCU_EXT_COUNT, level);
}

"""+a)
    a='    qdev_init_gpio_in_named(dev, scu_handle_input_b, "EXB", SCU_EXT_COUNT);'
    s=once(s,a,a+'\n    qdev_init_gpio_in_named(dev, scu_handle_exi_compat, "EXI", SCU_EXT_COUNT * 2);')
    (root/"hw/ifx16/scu/scu.c").write_text(s)
    p=root/"hw/ifx16/soc/soc.c";s=p.read_text()
    a="""        const char *signal = watchdog_signals[i];
        qdev_connect_gpio_out_named(cpu, signal, 0, qdev_get_gpio_in_named(wdt, signal, 0));"""
    s=once(s,a,"""        const char *signal = watchdog_signals[i];
        if (C166_SOC_GET_CLASS(soc)->chip == &pmb7850_chip &&
            !strcmp(signal, "EINIT")) {
            DeviceState *splitter = qdev_new(TYPE_SPLIT_IRQ);
            object_property_add_child(OBJECT(soc), "einit-splitter", OBJECT(splitter));
            qdev_prop_set_uint16(splitter, "num-lines", 2);
            qdev_realize_and_unref(splitter, NULL, &error_abort);
            qdev_connect_gpio_out(splitter, 0, qdev_get_gpio_in_named(wdt, signal, 0));
            qdev_connect_gpio_out(splitter, 1, qdev_get_gpio_in_named(soc_get_module(soc, "SCU"), "EINIT", 0));
            qdev_connect_gpio_out_named(cpu, signal, 0, qdev_get_gpio_in(splitter, 0));
        } else {
            qdev_connect_gpio_out_named(cpu, signal, 0, qdev_get_gpio_in_named(wdt, signal, 0));
        }""")
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]),Path(sys.argv[2]))
