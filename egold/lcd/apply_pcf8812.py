#!/usr/bin/env python3
"""Independent PCF8812 panel model and synthetic board fixture.
No claim that the fixture is the actual C55 wiring. Do not replace the
working C60 Epson board or stable S-Gold.
"""
import argparse
from pathlib import Path

def apply(root,board):
    p=root/"hw/lcd/Kconfig"
    p.write_text(p.read_text()+"\nconfig PCF8812\n    bool\n    select LCD\n")
    p=root/"hw/lcd/meson.build"
    p.write_text(p.read_text()+"\nsystem_ss.add(when: 'CONFIG_PCF8812', if_true: files('pcf8812/pcf8812.c'))\n")
    p=root/"hw/ifx16/Kconfig";s=p.read_text()
    anchor="    select S1D15G14"
    if s.count(anchor)!=1:raise RuntimeError("LCD Kconfig anchor missing")
    p.write_text(s.replace(anchor,anchor+"\n    select PCF8812",1))
    dst=root/"hw/lcd/pcf8812/pcf8812.c";dst.parent.mkdir(parents=True,exist_ok=True)
    dst.write_text(Path(__file__).with_name("pcf8812.c").read_text())
    source=board.with_name("siemens-c60-epson.toml").read_text()
    anchor='type = "s1d15g14"'
    if source.count(anchor)!=1:raise RuntimeError("Synthetic LCD fixture anchor missing")
    board.with_name("pcf8812-synthetic.toml").write_text(source.replace(anchor,'type = "pcf8812"',1))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);p.add_argument("board",type=Path);a=p.parse_args();apply(a.qemu,a.board)
