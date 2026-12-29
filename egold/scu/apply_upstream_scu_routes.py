#!/usr/bin/env python3
"""Preserve the existing experimental PMB7850 eight-line SCU IRQ routing.
The newer SCU implements separate EXA/EXB signals and all eight edge modes,
but the pinned SoC table connects only FEX0 (node 24). The previous board
profile uses consecutive ITC nodes 24..31, with EXI6 at node 30. This is an
explicit board-model candidate; only FEX0 is directly identified by current
egold-dev generated headers, so higher routing remains to be verified on
hardware. No guest register/firmware modification.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"hw/ifx16/soc/chips.c"
s=p.read_text()
a="static const int pmb7850_scu_irqs[] = { 24 };"
if s.count(a)!=1:raise RuntimeError("SCU routing table changed")
p.write_text(s.replace(a,"static const int pmb7850_scu_irqs[] = { 24, 25, 26, 27, 28, 29, 30, 31 };"))
