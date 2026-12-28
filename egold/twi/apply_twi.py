#!/usr/bin/env python3
"""Add experimental PMB7850 TWI MMIO, confirmed by C60 firmware trace."""
import argparse
from pathlib import Path
def apply(root):
    c=root/"hw/ifx16/soc/chips.c"; m=root/"hw/ifx16/meson.build"
    s=c.read_text(); t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    regs=[(0x12,0xec12),(0x14,0xec14),(0x16,0xec16)]+[(0x80+2*i,0xec80+2*i) for i in range(64)]
    defn="static const C166ChipMmio pmb7850_twi_mmio[] = {\n"+''.join(f"    {{ 0x{x:02x}, 0x{y:04X} }},\n" for x,y in regs)+"};\n"
    s=s.replace(a,defn+a+'\n    { "TWI", "pmb7850-twi", "", pmb7850_twi_mmio, ARRAY_SIZE(pmb7850_twi_mmio), NULL, 0 },')
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    assert t.count(a)==1;t=t.replace(a,a+"\n  'twi/pmb7850_twi.c',")
    dst=root/"hw/ifx16/twi/pmb7850_twi.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_twi.c").read_text())
    c.write_text(s);m.write_text(t)

    # Optional GPIO bitbang transport routes the same register bank, only
    # when explicitly selected. Other boards keep their original GPIO behavior.
    port=root/"hw/ifx16/port/port.c";s=port.read_text()
    a='#include "hw/core/pinmux.h"'
    assert s.count(a)==1
    s=s.replace(a,a+'\n#include "hw/core/qdev-properties.h"\n#include "hw/core/qdev-properties-system.h"')
    a='#define PORT_COUNT 9'
    assert s.count(a)==1
    s=s.replace(a,'''bool pmb7850_twi_gpio_sda(DeviceState *dev);
void pmb7850_twi_gpio_update(DeviceState *dev, bool scl, bool master_sda);

'''+a)
    a='    PortState ports[PORT_COUNT];'
    assert s.count(a)==1
    s=s.replace(a,a+'\n    bool p6_i2c;\n    DeviceState *twi_peer;')
    a='static uint16_t port_read_pins(Pmb7850Port *p, int index) {'
    assert s.count(a)==1
    s=s.replace(a,'''/* Output low pulls the line down, input release permits the board pull-up. */
static uint16_t port6_master_lines(const PortState *port) {
    return (port->data | ~port->direction) & 0x3000;
}

'''+a)
    a='    return levels;\n}'
    assert s.count(a)==1
    s=s.replace(a,'''    if (index == 6 && p->p6_i2c && p->twi_peer) {
        uint16_t lines = port6_master_lines(port);
        if (!pmb7850_twi_gpio_sda(p->twi_peer))
            lines &= ~0x2000;
        levels = (levels & ~0x3000) | lines;
    }
    return levels;
}''')
    a='    port_update_pins(p, index, &previous);'
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if (index == 6 && p->p6_i2c && p->twi_peer) {
        uint16_t lines = port6_master_lines(port);
        pmb7850_twi_gpio_update(p->twi_peer, !!(lines & 0x1000),
                                !!(lines & 0x2000));
    }''')
    a='static void port_class_init(ObjectClass *oc, const void *_data) {'
    assert s.count(a)==1
    s=s.replace(a,'''static const Property port_twi_properties[] = {
    DEFINE_PROP_BOOL("p6-i2c", Pmb7850Port, p6_i2c, false),
    DEFINE_PROP_LINK("twi-peer", Pmb7850Port, twi_peer, "pmb7850-twi", DeviceState *),
};

'''+a)
    a='    DEVICE_CLASS(oc)->vmsd = &vmstate_port;'
    assert s.count(a)==1
    s=s.replace(a,a+'\n    device_class_set_props(DEVICE_CLASS(oc), port_twi_properties);')
    port.write_text(s)
    soc=root/"hw/ifx16/soc/soc.c";s=soc.read_text()
    a='static void soc_connect_core(C166Soc *soc) {'
    assert s.count(a)==1
    s=s.replace(a,a+'''
    if (has_module(soc, "PORT") && has_module(soc, "TWI")) {
        object_property_set_link(OBJECT(soc_get_module(soc, "PORT")),
                                 "twi-peer", OBJECT(soc_get_module(soc, "TWI")),
                                 &error_abort);
    }''')
    soc.write_text(s)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
