#!/usr/bin/env python3
"""E-Gold+ startup identity registers.
E800=0x1203 is the single supported identity in original C60 FW27's
12-byte descriptor table at 87E088. Experimental inferred XBUS identity
only; not a claim of DSP model or silicon measurement. No DSP execution.
SSC/CAPCOM ID values are documented in hwdb soc/c166/pmb7850.cfg.
"""
import argparse
from pathlib import Path
def apply(root):
    p=root/"hw/ifx16/soc/chips.c";s=p.read_text()
    anchor='    { "CGU.ID",         0xEFC8, 0xAE01 },'
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+"""
    { "XBUS2.STARTUP_ID", 0xE800, 0x1203 },
    { "SSC.ID",           0xF044, 0x4503 },
    { "CAPCOM1.ID",       0xFFEC, 0x5001 },
    { "CAPCOM2.ID",       0xFFEE, 0x5001 },
""")
    p.write_text(s)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
