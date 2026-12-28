#!/usr/bin/env python3
"""Add the experimental PMB7850 RTC based on Infineon C165UTAH RTC map,
32.768 kHz C60 oscillator and actual C60 FW27 access handshake.
Do not change PMIC/watchdog or original firmware.
"""
import argparse
from pathlib import Path
def apply(root):
    c=root/"hw/ifx16/soc/chips.c"
    m=root/"hw/ifx16/meson.build"
    s=c.read_text(); t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    s=s.replace(a, """static const C166ChipMmio pmb7850_rtc_mmio[] = {
    { 0x00, 0xF0C8 }, { 0x02, 0xF0CC }, { 0x04, 0xF0CE },
    { 0x06, 0xF0D0 }, { 0x08, 0xF0D2 }, { 0x0A, 0xF0D4 },
    { 0x0C, 0xF0D6 }, { 0x0E, 0xF1C8 }, { 0x10, 0xF1CC },
    { 0x12, 0xEFD6 },
};
"""+a+'\n    { "RTC", "pmb7850-rtc", "", pmb7850_rtc_mmio, ARRAY_SIZE(pmb7850_rtc_mmio), NULL, 0 },')
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    assert t.count(a)==1
    t=t.replace(a,a+"\n  'rtc/pmb7850_rtc.c',")
    dst=root/"hw/ifx16/rtc/pmb7850_rtc.c"
    dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_rtc.c").read_text())
    c.write_text(s);m.write_text(t)
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("qemu",type=Path);apply(ap.parse_args().qemu)
