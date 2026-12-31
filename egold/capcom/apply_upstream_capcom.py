#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Backport measured upstream CAPCOM direct/kernel, pin 3772a1321.
Do not change unrelated upstream C166/USART or stable S-Gold project.
This replaces only the provisional CAPCOM patches in this experimental build."""
from pathlib import Path
import shutil,sys
root,up=map(Path,sys.argv[1:3])
paths=(
 "hw/ifx/capcom/capcom.c","hw/ifx/capcom/capcom-direct.c",
 "hw/ifx/capcom/capcom-kernel.c","hw/ifx/capcom/capcom-kernel.h",
 "hw/ifx16/cgu/cgu.c","hw/ifx16/cgu/regs.c","hw/ifx16/cgu/regs.h",
 "include/hw/ifx/mod16-regs.h",
)
for name in paths:
    dst=root/name
    assert (up/name).is_file(),name
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(up/name,dst)
def edit(name,a,b):
    p=root/name;s=p.read_text()
    assert s.count(a)==1,(name,a,s.count(a))
    p.write_text(s.replace(a,b,1))
edit("hw/ifx/meson.build",
     "system_ss.add(when: 'CONFIG_IFX_CAPCOM', if_true: files('capcom/capcom.c', 'capcom/regs.c'))",
     """system_ss.add(when: 'CONFIG_IFX_CAPCOM', if_true: files(
  'capcom/capcom.c','capcom/capcom-direct.c','capcom/capcom-kernel.c','capcom/regs.c',
))""")
edit("hw/ifx/Kconfig","config IFX_CAPCOM\n    bool\n    select IFX_MOD",
     "config IFX_CAPCOM\n    bool\n    select IFX_MOD\n    select PWM_BUS")
edit("hw/ifx16/Kconfig","    select I2C","    select I2C\n    select IFX_CAPCOM")
edit("hw/ifx16/gpt/gpt.c","    qemu_irq irqs[GPT_IRQ_COUNT];",
     "    qemu_irq irqs[GPT_IRQ_COUNT];\n    qemu_irq t6_overflow;")
edit("hw/ifx16/gpt/gpt.c","        ifx16_counter_reload(&timer->counter, p->caprel);\n    qemu_irq_pulse(p->irqs[gpt_timers[index].irq]);",
     "        ifx16_counter_reload(&timer->counter, p->caprel);\n    if (index == GPT_TIMER_T6) qemu_irq_pulse(p->t6_overflow);\n    qemu_irq_pulse(p->irqs[gpt_timers[index].irq]);")
edit("hw/ifx16/gpt/gpt.c",'    qdev_init_gpio_out_named(dev, p->irqs, "irq", GPT_IRQ_COUNT);',
     '    qdev_init_gpio_out_named(dev, p->irqs, "irq", GPT_IRQ_COUNT);\n    qdev_init_gpio_out_named(dev, &p->t6_overflow, "T6OFL", 1);')
edit("hw/ifx16/soc/soc.c","        qdev_connect_gpio_out_named(out, wire->out_line, wire->out_n,",
     "        split_irq_connect_gpio_out(out, wire->out_line, wire->out_n,")
# Exact measured address/IRQ mapping from pinned upstream chips.c, no
# unrelated usart conversion. Channel7 has no interrupt node.
new=(up/"hw/ifx16/soc/chips.c").read_text()
start=new.index("static const C166ChipMmio pmb7850_capcom1_mmio[]")
end=new.index("static const C166ChipMmio pmb7850_cgu_mmio[]",start)
mapping=new[start:end]
a="static const C166ChipModule pmb7850_modules[] = {"
edit("hw/ifx16/soc/chips.c",a,mapping+a+"""
    { "CAPCOM1", "ifx-capcom-direct", "FCAPCOM", pmb7850_capcom1_mmio, ARRAY_SIZE(pmb7850_capcom1_mmio), pmb7850_capcom1_irqs, ARRAY_SIZE(pmb7850_capcom1_irqs) },
    { "CAPCOM2", "ifx-capcom-direct", "FCAPCOM", pmb7850_capcom2_mmio, ARRAY_SIZE(pmb7850_capcom2_mmio), pmb7850_capcom2_irqs, ARRAY_SIZE(pmb7850_capcom2_irqs) },""")
a="static const C166ChipProperty pmb7850_properties[] = {"
edit("hw/ifx16/soc/chips.c",a,a+"""
    { "CAPCOM1", "revision", "0x01" },
    { "CAPCOM2", "revision", "0x01" },
    { "CAPCOM1", "timer-write-compare", "on" },
    { "CAPCOM2", "timer-write-compare", "on" },""")
a="static const C166ChipWire pmb7850_wires[] = {"
edit("hw/ifx16/soc/chips.c",a,a+"""
    { "GPT", "T6OFL", 0, "CAPCOM1", "T6OFL", 0 },
    { "GPT", "T6OFL", 0, "CAPCOM2", "T6OFL", 0 },""")
