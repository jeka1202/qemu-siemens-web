#!/usr/bin/env python3
"""Opt-in, category-only runtime observation for calls/returns in low code.
No guest reads, operands, registers, stack, raw instruction words, or targets.
The existing native execution trace provides temporal context separately.
"""
from pathlib import Path
import re
import sys

KINDS = ("CALLA", "CALLR", "CALLS", "CALLI", "PCALL",
         "RET", "RETS", "RETP", "RETI")

def apply(root):
    header=root/"target/c166/helper.h"
    text=header.read_text()
    if "egold_display_control_kind" in text:raise RuntimeError("already patched")
    text += "\nDEF_HELPER_1(egold_display_control_kind, void, i32)\n"
    header.write_text(text)

    helpers=root/"target/c166/op_helper.c"
    text=helpers.read_text()
    if '#include "qemu/log.h"' not in text:
        text=text.replace('#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"',1)
    text += r"""
/* Pure observation: report only the fixed instruction class; no PC,
 * target, operands or memory accesses. The caller invokes this for an
 * attempted low-address control instruction, not a retired instruction. */
void HELPER(egold_display_control_kind)(uint32_t kind)
{
    static unsigned count;
    if (kind < 9 && count < 200000) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-display-control kind=%u\n", kind);
    } else if (count == 200000) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-display-control truncated\n");
    }
}
"""
    helpers.write_text(text)

    translate=root/"target/c166/translate.c"
    text=translate.read_text()
    for kind,name in enumerate(KINDS):
        expr=r"(^static bool trans_"+name+r"\(DisasContext \*ctx, [^\n]+\) \{\n)"
        replacement=r"\1"+f'    if (ctx->pc < 0x800000 && g_strcmp0(g_getenv("EGOLD_DISPLAY_CONTROL_KIND"), "1") == 0) {{\n        gen_helper_egold_display_control_kind(tcg_constant_i32({kind}));\n    }}\n'
        text,n=re.subn(expr,lambda m:m[0]+replacement[2:],text,flags=re.M)
        if n!=1:raise RuntimeError("control category decoder anchor missing")
    translate.write_text(text)

if __name__=="__main__":
    apply(Path(sys.argv[1]))
