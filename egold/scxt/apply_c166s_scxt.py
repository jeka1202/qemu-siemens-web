#!/usr/bin/env python3
"""C166SV1 silicon erratum AI00006648 (CPU_SCXT_SP), not a firmware patch.

Infineon Errata Sheet C166SubS_2004-06 v1.4, section 1.1:
https://www.infineon.com/assets/row/public/documents/10/52/c166subs-2004-06-erratas-v1.4.pdf
SCXT reg,mem using the physical SP register reads the new SP value, not
the old one. Real C60 FW27 deliberately relies on this behavior in IRQ41.
Other memory operands and other C166 CPU models retain normal semantics.
"""
from pathlib import Path
import argparse

def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("missing/ambiguous anchor "+repr(a))
    return s.replace(a,b,1)

def apply(root):
    h=root/"target/c166/cpu.h";c=root/"target/c166/cpu.c";t=root/"target/c166/translate.c"
    s=h.read_text();s=once(s,"    bool advances_pointer_first;","    bool advances_pointer_first;\n    /* C166SV1 AI00006648: SCXT mem pointing at SP reads the decremented SP. */\n    bool scxt_sp_after_push;");h.write_text(s)
    s=c.read_text();s=once(s,".advances_pointer_first = true, .has_writable_mulip = true,", ".advances_pointer_first = true, .scxt_sp_after_push = true, .has_writable_mulip = true,");c.write_text(s)
    s=t.read_text();s=once(s,'''static bool trans_SCXT_rm(DisasContext *ctx, arg_SCXT_rm *a) {
    return switch_context(ctx, a->r, load_direct_operand(ctx, extend_address(ctx, a->mem), false));
}''','''static bool trans_SCXT_rm(DisasContext *ctx, arg_SCXT_rm *a) {
    TCGv_i32 addr = extend_address(ctx, a->mem);
    TCGv_i32 value = load_direct_operand(ctx, addr, false);

    /* AI00006648: only an actual SP MMIO operand has the silicon quirk.
     * A DPP/EXT mapping with the same low address remains ordinary memory. */
    if (ctx->env->model->scxt_sp_after_push) {
        TCGv_i32 src = tcg_temp_new_i32();
        tcg_gen_movcond_i32(TCG_COND_EQ, src, addr, tcg_constant_i32(0xFE12),
                            offset_sp(-2), value);
        value = src;
    }
    return switch_context(ctx, a->r, value);
}''');t.write_text(s)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
