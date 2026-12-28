#!/usr/bin/env python3
"""Map experimentally inferred C60 PMB7850 mailbox registers only."""
import argparse
from pathlib import Path
def apply(root):
    c=root/"hw/ifx16/soc/chips.c";m=root/"hw/ifx16/meson.build"
    s=c.read_text();t=m.read_text()
    a="static const C166ChipModule pmb7850_modules[] = {"
    assert s.count(a)==1
    s=s.replace(a,"""static const C166ChipMmio pmb7850_mailbox_mmio[] = {
    { 0x00, 0xE806 }, { 0x02, 0xEF3A },
    { 0x04, 0xEF3E }, { 0x06, 0xF1B2 },
};
"""+a+'\n    { "MAILBOX", "pmb7850-mailbox", "", pmb7850_mailbox_mmio, ARRAY_SIZE(pmb7850_mailbox_mmio), NULL, 0 },')
    a="  'cgu/cgu.c', 'cgu/regs.c',"
    assert t.count(a)==1
    t=t.replace(a,a+"\n  'mailbox/pmb7850_mailbox.c',")
    dst=root/"hw/ifx16/mailbox/pmb7850_mailbox.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pmb7850_mailbox.c").read_text())
    c.write_text(s);m.write_text(t)
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("qemu",type=Path);apply(ap.parse_args().qemu)
