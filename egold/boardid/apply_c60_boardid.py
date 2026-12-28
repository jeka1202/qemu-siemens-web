#!/usr/bin/env python3
"""Expose C60 board-identification GPIO pads via existing PMB7850 port.
Original FW27 reads P7.10/P7.12/P8.14 and P3.10 at 84509C..8450D8.
The C60 image expects high P7.10 and P3.10, low P7.12/P8.14.
The pull levels are a firmware-inferred C60 board profile, not a claim
of measured schematic wiring. Inputs stay overridable by output pins.
"""
from pathlib import Path
import argparse
def apply(root,board):
    p=root/"hw/ifx16/soc/chips.c";s=p.read_text()
    old='    { "P7_4" },'
    assert s.count(old)==1
    s=s.replace(old,old+'\n    { "P3_10" },\n    { "P7_10" },\n    { "P7_12" },\n    { "P7_13" },\n    { "P8_14" },\n    { "P6_12" },\n    { "P6_13" },')
    # C166 Port 6 data and direction, documented FFCC/FFCE. The pinned
    # PMB7850 port model already implements ECC/ECE; only SoC mapping was absent.
    # Physical chip-select/pad wiring in MC60 is not inferred from these registers.
    old="    { 0x0ECA,   0xFFCA },"
    assert s.count(old)==1
    s=s.replace(old,old+"\n    { 0x0ECC,   0xFFCC },\n    { 0x0ECE,   0xFFCE },")
    p.write_text(s)
    b=board.read_text()
    assert "[gpio.inputs]" not in b
    board.write_text(b+"\n# Experimental C60 board ID pulls inferred from original FW27.\n[gpio.inputs]\nP3_10 = 1\nP7_10 = 1\nP7_12 = 0\nP8_14 = 0\n")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);p.add_argument("board",type=Path);a=p.parse_args();apply(a.qemu,a.board)
