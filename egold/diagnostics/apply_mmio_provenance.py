#!/usr/bin/env python3
"""Bounded read-only provenance of IC41 in the pinned C166 model."""
from pathlib import Path
import re,sys

def once(s,a,b):
    if s.count(a)!=1:
        raise RuntimeError("Patch anchor missing or ambiguous: "+a)
    return s.replace(a,b,1)

def apply(root):
    p=root/"hw/ifx16/itc/itc.c"
    s=p.read_text()
    s=once(s,'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"')
    a="static C166IrqRequest itc_select_request(C166Itc *p) {"
    s=once(s,a,r'''
/* Only model IC41 provenance; no routing changes, no PEC payloads. */
static void egold_itc41(C166Itc *p, const char *event, uint32_t node,
                       bool pec, int result) {
    static unsigned count;
    if (node != 41 || g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") != 0) {
        return;
    }
    if (count < 32768) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-itc41 ns=%" PRId64 " event=%s enabled=%u pending=%u level=%u group=%u pec=%u result=%d\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL), event,
            !!(p->ic[node] & ITC_IC_IE), !!(p->ic[node] & ITC_IC_IR),
            node_level(p->ic[node]), node_group(p->ic[node]),
            (unsigned)pec, result);
    } else if (count == 32768) {
        ++count;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-itc41 truncated\n");
    }
}
'''+a)
    a="static void itc_acknowledge(C166IrqController *controller, const C166IrqRequest *request) {\n    C166Itc *p = C166_ITC(controller);"
    s=once(s,a,a+'\n    egold_itc41(p, "ack", request->vector, request->is_pec, -1);')
    a="    if (result == PEC_TRANSFER_FINISHED)"
    s=once(s,a,'    egold_itc41(p, "pec", request->vector, true, result);\n'+a)
    a="    if (level && !(p->ic[n] & ITC_IC_IR)) {"
    s=once(s,a,'    if (level) {\n        egold_itc41(p, "gpio-high", n, false, -1);\n    }\n'+a)
    a="    c166_cpu_write_irq_request(p->cpu, &request);"
    s=once(s,a,'    if (offset == 41 * 2) {\n        egold_itc41(p, "register-write", 41, request.is_pending && request.vector == 41 && request.is_pec,\n                    request.is_pending && request.vector == 41);\n    }\n'+a)
    p.write_text(s)

    # Correlate actual IC41 service entry and RETI at the same nesting
    # depth. Compare only equality of the saved architectural context;
    # a scheduler may intentionally replace its return frame.
    p=root/"target/c166/interrupt.c";s=p.read_text()
    s=once(s,'#include "qemu/main-loop.h"','#include "qemu/main-loop.h"\n#include "qemu/log.h"\n#include "qemu/timer.h"')
    a="static void enter_service(CPUC166State *env, uint32_t vector, uint32_t return_pc, uintptr_t ra) {"
    s=once(s,a,r'''
typedef struct {
    bool valid;
    uint32_t return_pc, sp, cp, psw;
    int64_t entry_ns;
} EGoldIRQFrame;
static EGoldIRQFrame egold_irq_frames[256];
static unsigned egold_irq_returns;

static bool egold_irq_capture(void) {
    return g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0;
}

static unsigned egold_return_class(uint32_t pc) {
    return pc == 0x91f55a ? 1 : pc == 0x91f52c ? 2 : 0;
}
'''+a+r'''
    if (egold_irq_capture() && env->nesting < ARRAY_SIZE(egold_irq_frames)) {
        egold_irq_frames[env->nesting].valid = false;
    }
''')
    a="    enter_service(env, irq->vector, env->pc, 0);"
    s=once(s,a,r'''
    bool observe = irq->vector == 41 && egold_irq_capture() &&
                   env->nesting < ARRAY_SIZE(egold_irq_frames);
    unsigned depth = env->nesting;
    EGoldIRQFrame entry = {0};
    if (observe) {
        uint32_t segment = (env->block_flags & C166_TB_UNSEGMENTED) ? 0 :
            (env->block_flags & C166_TB_CROSSED) ? env->csp : env->pc >> 16;
        entry.return_pc = c166_make_pc(segment, env->pc & 0xffff);
        entry.sp = env->sp;
        entry.cp = env->cp;
        entry.psw = c166_get_psw(env);
        entry.valid = true;
    }
'''+a+r'''
    if (observe) {
        entry.entry_ns = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        egold_irq_frames[depth] = entry;
    }
''')
    a="void HELPER(reti)(CPUC166State *env) {\n    uintptr_t ra = GETPC();"
    s=once(s,a,a+r'''
    EGoldIRQFrame entry = {0};
    if (egold_irq_capture() && env->nesting &&
        env->nesting <= ARRAY_SIZE(egold_irq_frames)) {
        entry = egold_irq_frames[env->nesting - 1];
        egold_irq_frames[env->nesting - 1].valid = false;
    }
''')
    # This is after actual pops and architectural PC restoration. No
    # guessed stack values or forced return. Exclude failed odd-IP returns.
    a="    if (is_stack_checked && env->sp > env->stkun)\n        env->tfr |= C166_TFR_STKUF;"
    s=once(s,a,a+r'''
    if (entry.valid && egold_irq_returns < 8192) {
        ++egold_irq_returns;
        qemu_log_mask(LOG_GUEST_ERROR,
            "egold-ic41-context entry_ns=%" PRId64 " return_ns=%" PRId64
            " pc_equal=%u sp_equal=%u cp_equal=%u psw_equal=%u"
            " entry_class=%u return_class=%u\n",
            entry.entry_ns, qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),
            (unsigned)(entry.return_pc == env->pc),
            (unsigned)(entry.sp == env->sp), (unsigned)(entry.cp == env->cp),
            (unsigned)(entry.psw == psw), egold_return_class(entry.return_pc),
            egold_return_class(env->pc));
    } else if (entry.valid && egold_irq_returns == 8192) {
        ++egold_irq_returns;
        qemu_log_mask(LOG_GUEST_ERROR, "egold-ic41-context truncated\n");
    }
''')
    p.write_text(s)

    p=root/"target/c166/translate.c"
    s=p.read_text()
    if '#include "qemu/log.h"' not in s:
        s=once(s,'#include "qemu/osdep.h"','#include "qemu/osdep.h"\n#include "qemu/log.h"')
    a="} DisasContext;"
    s=once(s,a,'    const char *egold_flag_kind;\n    int egold_flag_op;\n'+a+r'''

static void egold_b102_flag_writer(DisasContext *ctx, unsigned mask);

/* Translator annotation only at three already observed MMIO write PCs.
 * No guest code bytes, branch targets, immediates or full disassembly.
 * An observed access from that same PC is required to infer execution. */
static inline void egold_mmio_insn(DisasContext *ctx, const char *kind, int mask) {
    if ((ctx->pc == 0x9775da || ctx->pc == 0x9775de ||
         ctx->pc == 0x973fcc) &&
        g_strcmp0(g_getenv("EGOLD_MMIO_TRACE"), "1") == 0) {
        qemu_log_mask(LOG_GUEST_ERROR, "egold-mmio-insn pc=%06x kind=%s mask=%d\n",
                      ctx->pc, kind, mask);
    }
}
''')
    # Only the 16 TB entries independently observed in the 0.75 B102
    # snapshot. Translation metadata is not an executed opcode trace.
    a="static void goto_tb(DisasContext *ctx, unsigned slot, uint32_t target) {"
    s=once(s,a,r'''
static bool egold_b102_selected_tb(DisasContext *ctx) {
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") != 0) {
        return false;
    }
    switch (ctx->base.pc_first) {
    case 0x86b0be:
    case 0x86b0c4:
    case 0x86b0ca:
    case 0x86b0d0:
    case 0x86b0d6:
    case 0x86b0dc:
    case 0x86b0e2:
    case 0x86b0e8:
    case 0x86b0ee:
    case 0x86b0f6:
    case 0x86b0fe:
    case 0x86b106:
    case 0x86b10e:
    case 0x86b116:
    case 0x86b11e:
    case 0xdc9152:
    case 0xdc915e:
    case 0x86b202:
    case 0xdc9166:
    case 0xdc91c0:
    case 0x86b06c:
    case 0x91f53a:
    case 0x91f548:
    case 0x973fcc:
    case 0x973fce:
    case 0x91f554:
    case 0x91f556:
    case 0x91f558:
    case 0x91ef82: case 0x91ef8a: case 0x91ef92: case 0x91ef9a: case 0x91efa2:
    case 0x91f506: case 0x977b1c: case 0x977b1e: case 0x977b2a:
    case 0x977b2e: case 0x91f55a: case 0xdc91c4: case 0xdc9376:
    case 0xdc938a: case 0xdc9e62: case 0xdc9e66: case 0xdc9e6c:
    case 0xdc9e74: case 0x86b282: case 0x86b28c: case 0x86b2be:
        return true;
    default: return false;
    }
}

/* Translated metadata can repeat because of TB variants. Deduplicate exact
 * rows rather than exhausting the cap upon repeated recompilation. Runtime
 * helpers are emitted independently, on every selected translation. */
static void egold_b102_log_once(char *line) {
    static GHashTable *seen;
    static bool truncated;
    if (!seen) seen = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL);
    if (g_hash_table_contains(seen, line)) {
        g_free(line);
        return;
    }
    if (g_hash_table_size(seen) >= 4096) {
        if (!truncated) {
            qemu_log_mask(LOG_GUEST_ERROR, "egold-b102-flow truncated\n");
            truncated = true;
        }
        g_free(line);
        return;
    }
    g_hash_table_add(seen, line);
    qemu_log_mask(LOG_GUEST_ERROR, "%s", line);
}

static void egold_b102_flag_writer(DisasContext *ctx, unsigned mask) {
    if (!egold_b102_selected_tb(ctx)) return;
    gen_helper_egold_runtime_flags(tcg_env, tcg_constant_i32(ctx->pc),
        tcg_constant_i32(mask));
    egold_b102_log_once(g_strdup_printf(
        "egold-b102-flag-writer tb=%06x pc=%06x kind=%s op=%d mask=%u\n",
        (unsigned)ctx->base.pc_first, ctx->pc,
        ctx->egold_flag_kind ? ctx->egold_flag_kind : "unknown",
        ctx->egold_flag_op, mask));
}

static void egold_b102_decoder(DisasContext *ctx, const char *kind, int cc, int extended) {
    if (!egold_b102_selected_tb(ctx)) return;
    egold_b102_log_once(g_strdup_printf(
        "egold-b102-decoder tb=%06x pc=%06x kind=%s cc=%d extended=%d\n",
        (unsigned)ctx->base.pc_first, ctx->pc, kind, cc, extended));
}

static void egold_b102_edge(DisasContext *ctx, unsigned slot, uint32_t target) {
    if (!egold_b102_selected_tb(ctx)) return;
    egold_b102_log_once(g_strdup_printf(
        "egold-b102-edge tb=%06x pc=%06x slot=%u target=%06x\n",
        (unsigned)ctx->base.pc_first, ctx->pc, slot, target));
}

static void egold_b102_emit_runtime(DisasContext *ctx, unsigned slot, TCGv_i32 target) {
    if (egold_b102_selected_tb(ctx)) {
        gen_helper_egold_runtime_edge(tcg_env,
            tcg_constant_i32(ctx->base.pc_first), tcg_constant_i32(ctx->pc),
            tcg_constant_i32(slot), target);
    }
}
'''+a+'\n    egold_b102_edge(ctx, slot, target);\n    egold_b102_emit_runtime(ctx, slot, tcg_constant_i32(target));')
    a="static void jump_indirect(DisasContext *ctx, TCGv_i32 target) {"
    s=once(s,a,a+"\n    egold_b102_edge(ctx, 2, 0);") # 2 denotes indirect, no target value
    # The helper is emitted into the chosen runtime path, not into insn_start.
    a="    gen_set_label(valid);\n    store_ext_state(ctx);\n    tcg_gen_mov_i32(cpu_pc, target);"
    s=once(s,a,"    gen_set_label(valid);\n    egold_b102_emit_runtime(ctx, 2, target);\n    store_ext_state(ctx);\n    tcg_gen_mov_i32(cpu_pc, target);")
    a="        case DISAS_UPDATE:\n            store_ext_state(ctx);"
    s=once(s,a,"        case DISAS_UPDATE:\n            egold_b102_emit_runtime(ctx, 3, tcg_constant_i32(ctx->next_pc));\n            store_ext_state(ctx);")
    a="        case DISAS_EXIT:\n            store_ext_state(ctx);"
    s=once(s,a,"        case DISAS_EXIT:\n            egold_b102_emit_runtime(ctx, 4, tcg_constant_i32(ctx->next_pc));\n            store_ext_state(ctx);")
    branch_kinds={"JB","JNB","JBC","JNBS","JMPR","JMPA","JMPS","JMPI",
                  "CALLA","CALLR","CALLS","CALLI","PCALL","TRAP",
                  "RET","RETS","RETP","RETI"}
    def flow_annotate(m):
        name=m.group(1)
        if name not in branch_kinds:return m.group(0)
        cc="a->cond" if name in ("JMPR","JMPA","JMPI","CALLA","CALLI") else "-1"
        ext="a->extended" if name in ("JMPA","CALLA") else "-1"
        return m.group(0)+f'\n    egold_b102_decoder(ctx, "{name}", {cc}, {ext});'
    s=re.sub(r"static bool trans_([A-Z][A-Za-z0-9_]*)\(DisasContext \*ctx, arg_[A-Za-z0-9_]+ \*[A-Za-z_][A-Za-z0-9_]*\) \{",flow_annotate,s)
    # RETI bypasses jump_indirect. Observe the target only after the helper
    # actually restored the PC and returned; slot5 is distinct from JMPI.
    a="    gen_helper_reti(tcg_env);\n    tcg_gen_lookup_and_goto_ptr();"
    s=once(s,a,"    egold_b102_edge(ctx, 2, 0);\n    gen_helper_reti(tcg_env);\n    if (egold_b102_selected_tb(ctx)) egold_b102_emit_runtime(ctx, 5, load_env(offsetof(CPUC166State, pc)));\n    tcg_gen_lookup_and_goto_ptr();")
    # Capture actual same-TB flag writer PCs, not values, using the committed
    # flag update sites. Do not count held or suppressed writes.
    for a,mask in [
        ("    tcg_gen_mov_i32(cc_e, e);",3),
        ("    tcg_gen_mov_i32(cc_e, test_end_of_table(value, is_byte));",1),
        ("    tcg_gen_movi_i32(cc_e, 1);",1)]:
        # Deferred PSW writes and helper-only flag changes are deliberately
        # excluded: they need separate provenance, not a direct-setter claim.
        s=once(s,a,a+"\n    egold_b102_flag_writer(ctx, %d);"%mask)
    a="    ctx->pc = ctx->next_pc;"
    s=once(s,a,a+"\n    ctx->egold_flag_kind = NULL;\n    ctx->egold_flag_op = -1;")
    # The written SRAM word is now linked to TB 9219b2. Record an
    # instruction marker in actual decoded execution, not insn_start
    # (the latter would break TCG marker bookkeeping). Source probes for
    # moves use the same architectural bank or address as the real operand.
    selected_guard='((ctx->base.pc_first >= 0x90a300 && ctx->base.pc_first < 0x90a800) || (ctx->base.pc_first >= 0x944400 && ctx->base.pc_first < 0x944500) || ctx->base.pc_first == 0x9219b2 || ctx->base.pc_first == 0xdbbfae || (ctx->base.pc_first >= 0x921000 && ctx->base.pc_first < 0x921200) || (ctx->base.pc_first >= 0x923000 && ctx->base.pc_first < 0x923800) || (ctx->base.pc_first >= 0xdc9e00 && ctx->base.pc_first < 0xdc9f00) || (ctx->base.pc_first >= 0x86b200 && ctx->base.pc_first < 0x86b400)) && g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0'
    for name,bank in [("MOV_indr","write_bank"),("MOV_dispr","write_bank"),("MOV_predec","write_bank")]:
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({selected_guard}) {{
        gen_helper_egold_mem_source_gpr(ctx->{bank}, tcg_constant_i32(a->byte ? a->n : a->n * 2),
            tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
    }}
''')
    for name,width,off in [("MOV_mr","a->byte ? 1 : 2","a->byte ? op.index : op.index * 2"),
                          ("MOVBX_mr","1","op.index"),("PUSH","2","op.index * 2")]:
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({selected_guard}) {{
        ShortOperand op = decode_reg(ctx, a->r);
        if (op.is_gpr) {{
            gen_helper_egold_mem_source_gpr(ctx->read_bank, tcg_constant_i32({off}),
                tcg_constant_i32({width}), tcg_constant_i32(ctx->pc));
        }} else {{
            gen_helper_egold_mem_source_sfr(tcg_constant_i32(ctx->pc), tcg_constant_i32(op.addr));
        }}
    }}
''')
    for name,expr,direct in [("MOV_ii","extend_pointer(ctx, load_gpr(ctx, a->m))",False),
                             ("MOV_posti","extend_pointer(ctx, load_gpr(ctx, a->m))",False),
                             ("MOV_imem","extend_address(ctx, a->mem)",True),
                             ("MOV_memi","extend_pointer(ctx, load_gpr(ctx, a->n))",False)]:
        loader="load_direct_operand" if direct else "load_operand"
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{\n    TCGv_i32 value = {loader}(ctx, {expr}, a->byte);"
        s=once(s,a,f'''static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{
    TCGv_i32 source_addr = {expr};
    TCGv_i32 value = {loader}(ctx, source_addr, a->byte);
    if ({selected_guard}) {{
        gen_helper_egold_mem_source_address(tcg_env, source_addr, tcg_constant_i32(a->byte ? 1 : 2),
            tcg_constant_i32(ctx->pc), value);
    }}''')
    # Capture one further hop for the verified source writer at 9219f4.
    # Source probes use the actual read/write bank; ALU inputs are partial
    # provenance, not an assertion that the result equals the operand.
    writer_guard=selected_guard
    for name,bank,index,byte in [
        ("MOV_rr","read_bank","a->m","a->byte"),
        ("MOVBX_rr","read_bank","a->m","true"),
        ("ALU_rd","write_bank","a->n","a->byte"),
        ("ALU_rr","write_bank","a->n","a->byte"),
        ("ALU_rind","write_bank","a->n","a->byte"),
        ("ALU_rpost","write_bank","a->n","a->byte")]:
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({writer_guard}) {{
        gen_helper_egold_mem_source_gpr(ctx->{bank}, tcg_constant_i32({byte} ? {index} : {index} * 2),
            tcg_constant_i32({byte} ? 1 : 2), tcg_constant_i32(ctx->pc));
    }}
''')
    # Shifts and unary arithmetic have a real changed-GPR input. The
    # register shift count is another input, not traced by this primary chain.
    for name in ("SHL_i","SHR_i","ASHR_i","ROL_i","ROR_i","SHL_r","SHR_r","ASHR_r","ROL_r","ROR_r","NEG","NEGB","CPL","CPLB","PRIOR"):
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        byte="true" if name in ("NEGB","CPLB") else "false"
        bank="read_bank" if name=="PRIOR" else "write_bank"
        index="a->m" if name=="PRIOR" else "a->n"
        s=once(s,a,a+f'''
    if ({writer_guard}) {{
        gen_helper_egold_mem_source_gpr(ctx->{bank}, tcg_constant_i32({byte} ? {index} : {index} * 2),
            tcg_constant_i32({byte} ? 1 : 2), tcg_constant_i32(ctx->pc));
    }}
''')
    a="    TCGv_i32 value = extend_byte(load_direct_operand(ctx, extend_address(ctx, a->mem), true), a->sign);"
    s=once(s,a,f'''    TCGv_i32 source_addr = extend_address(ctx, a->mem);
    TCGv_i32 value = extend_byte(load_direct_operand(ctx, source_addr, true), a->sign);
    if ({writer_guard}) gen_helper_egold_mem_source_address(tcg_env, source_addr,
        tcg_constant_i32(1), tcg_constant_i32(ctx->pc), value);''')
    # CMPX advances the actual GPR used for the comparison, and bit field
    # instructions write one data destination. No source claim for other
    # decoder categories lacking an unambiguous operand probe.
    for name in ("CMPX_i","CMPX_w","CMPX_m"):
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({writer_guard}) gen_helper_egold_mem_source_gpr(ctx->read_bank,
        tcg_constant_i32(a->n * 2), tcg_constant_i32(2), tcg_constant_i32(ctx->pc));
''')
    for name,index in (("BSET","a->r"),("BCLR","a->r"),("BFLDL","a->q"),("BFLDH","a->q")):
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({writer_guard}) {{
        ShortOperand op = decode_bitoff(ctx, {index});
        if (op.is_gpr) gen_helper_egold_mem_source_gpr(ctx->read_bank,
            tcg_constant_i32(op.index * 2), tcg_constant_i32(2), tcg_constant_i32(ctx->pc));
        else gen_helper_egold_mem_source_sfr(tcg_constant_i32(ctx->pc), tcg_constant_i32(op.addr));
    }}
''')
    for name in ("ALU_rm","ALU_ri"):
        a=f"static bool trans_{name}(DisasContext *ctx, arg_{name} *a) {{"
        s=once(s,a,a+f'''
    if ({writer_guard}) {{
        ShortOperand op = decode_reg(ctx, a->r);
        if (op.is_gpr) {{
            gen_helper_egold_mem_source_gpr(ctx->read_bank,
                tcg_constant_i32(a->byte ? op.index : op.index * 2),
                tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
        }} else {{
            gen_helper_egold_mem_source_sfr(tcg_constant_i32(ctx->pc), tcg_constant_i32(op.addr));
        }}
    }}
''')
    a="    return move_to_reg(ctx, a->r, load_direct_operand(ctx, extend_address(ctx, a->mem), a->byte), a->byte);"
    s=once(s,a,f'''    TCGv_i32 source_addr = extend_address(ctx, a->mem);
    TCGv_i32 value = load_direct_operand(ctx, source_addr, a->byte);
    if ({writer_guard}) gen_helper_egold_mem_source_address(tcg_env, source_addr,
        tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc), value);
    return move_to_reg(ctx, a->r, value, a->byte);''')
    a="    return move_to_gpr(ctx, a->n, load_operand(ctx, extend_pointer(ctx, load_gpr(ctx, a->m)), a->byte), a->byte);"
    s=once(s,a,f'''    TCGv_i32 source_addr = extend_pointer(ctx, load_gpr(ctx, a->m));
    TCGv_i32 value = load_operand(ctx, source_addr, a->byte);
    if ({writer_guard}) gen_helper_egold_mem_source_address(tcg_env, source_addr,
        tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc), value);
    return move_to_gpr(ctx, a->n, value, a->byte);''')
    # Capture MOV_rpost data source after pointer update, so the
    # preceding pointer GPR write is classified but not attributed to it.
    a="    TCGv_i32 value = load_operand(ctx, extend_pointer(ctx, pointer), a->byte);\n\n    advance_pointer(ctx, a->m, pointer, operand_size(a->byte));"
    s=once(s,a,f'''    TCGv_i32 source_addr = extend_pointer(ctx, pointer);
    TCGv_i32 value = load_operand(ctx, source_addr, a->byte);

    advance_pointer(ctx, a->m, pointer, operand_size(a->byte));
    if ({writer_guard}) gen_helper_egold_mem_source_address(tcg_env, source_addr,
        tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc), value);''')
    a="    TCGv_i32 value = load_direct_operand(ctx, addr, a->byte);"
    s=once(s,a,a+f'''
    if ({writer_guard}) gen_helper_egold_mem_source_address(tcg_env, addr,
        tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc), value);''')
    mem_kinds={name:i+1 for i,name in enumerate(("MOV_mr","MOV_indr","MOV_dispr","MOV_predec",
        "MOV_ii","MOV_posti","MOV_ipost","MOV_imem","MOV_memi","MOVBX_mr","ALU_mr","PUSH",
        "CALLS","CALLA","CALLR","CALLI","PCALL","BSET","BCLR","BFLDL","BFLDH","MOV_rr","MOV_rd","MOV_ri",
        "MOV_rm","MOV_rind","MOV_rpost","MOV_rdisp","MOVBX_rr","MOVBX_rm","ALU_rd","ALU_ri","ALU_rr",
        "ALU_rm","ALU_rind","ALU_rpost","POP","SHL_i","SHR_i","ASHR_i","ROL_i","ROR_i","SHL_r","SHR_r","ASHR_r","ROL_r","ROR_r","NEG","NEGB","CPL","CPLB","PRIOR","CMPX_i","CMPX_w","CMPX_m","MUL","MULU","DIV","DIVU","DIVL","DIVLU","BCMP","BMOV","BMOVN","BOR","BAND","BXOR","SCXT_ri","SCXT_rm","JB","JNB","JBC","JNBS","JMPR","JMPA","JMPS","JMPI","TRAP","RET","RETS","RETP","RETI","MAC_reg","MAC_mem","MAC_idx","COMOV","COSTORE_reg","COSTORE_mem","NOP","ATOMIC","EXTR","EXT_i","EXT_r","IDLE","PWRDN","DISWDT","SRVWDT","EINIT","SRST"))}
    def flag_annotate(m):
        name=m.group(1)
        op="a->op" if name.startswith("ALU_") else "-1"
        kind=mem_kinds.get(name,0)
        op_tag=f'({op}+1)' if name.startswith('ALU_') else '0'
        return m.group(0)+f'\n    if (!ctx->egold_flag_kind) {{ ctx->egold_flag_kind = "{name}"; ctx->egold_flag_op = {op}; if ({selected_guard}) gen_helper_egold_mem_insn_begin(tcg_constant_i32(ctx->pc), tcg_constant_i32({kind}), tcg_constant_i32({op_tag})); }}'
    s=re.sub(r"static bool trans_([A-Z][A-Za-z0-9_]*)\(DisasContext \*ctx, arg_[A-Za-z0-9_]+ \*[A-Za-z_][A-Za-z0-9_]*\) \{",flag_annotate,s)
    # Observe actual translated GPR stores, keyed by the same bank pointer
    # and byte range used for the compared operand. Only bounded runtime
    # caller windows are retained; no data values or host addresses logged.
    a="    tcg_gen_st16_i32(value, ctx->write_bank, n * 2);"
    s=once(s,a,a+r'''
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_gpr_write(ctx->write_bank, tcg_constant_i32(n * 2),
            tcg_constant_i32(2), tcg_constant_i32(ctx->pc));
    }
''')
    a="        tcg_gen_st8_i32(value, ctx->write_bank, n);"
    s=once(s,a,a+r'''
        if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
            gen_helper_egold_gpr_write(ctx->write_bank, tcg_constant_i32(n),
                tcg_constant_i32(1), tcg_constant_i32(ctx->pc));
        }
''')
    a="static bool trans_ALU_rd(DisasContext *ctx, arg_ALU_rd *a) {"
    s=once(s,a,a+r'''
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0 &&
        a->op == ALU_CMP && (ctx->pc == 0xdc9168 || ctx->pc == 0xdc91d4 ||
                            ctx->base.pc_first == 0x86b0be)) {
        gen_helper_egold_gpr_compare(ctx->write_bank,
            tcg_constant_i32(a->byte ? a->n : a->n * 2),
            tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
    }
''')
    # Record the source of the actual MOV_rr after the first far return.
    # The read-bank may differ from write-bank in a delayed CP window.
    a="static bool trans_MOV_rr(DisasContext *ctx, arg_MOV_rr *a) {"
    s=once(s,a,a+r'''
    if (ctx->pc == 0xdc9166 && g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_gpr_compare(ctx->read_bank,
            tcg_constant_i32(a->byte ? a->m : a->m * 2),
            tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
    }
''')
    a="static bool trans_ALU_ri(DisasContext *ctx, arg_ALU_ri *a) {"
    s=once(s,a,a+r'''
    if (ctx->base.pc_first == 0x86b0be && a->op == ALU_CMP &&
        g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        ShortOperand op = decode_reg(ctx, a->r);
        if (op.is_gpr) {
            gen_helper_egold_gpr_compare(ctx->read_bank,
                tcg_constant_i32(a->byte ? op.index : op.index * 2),
                tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
        }
    }
''')
    a="    TCGv_i32 value = load_operand(ctx, displaced_address(ctx, a->m, a->imm), a->byte);"
    s=once(s,a,r'''    TCGv_i32 addr = displaced_address(ctx, a->m, a->imm);
    TCGv_i32 value = load_operand(ctx, addr, a->byte);
    if (ctx->pc == 0xdc915e && g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_first_input(tcg_env, addr, tcg_constant_i32(a->byte ? 1 : 2),
            tcg_constant_i32(ctx->pc));
    } else if (((ctx->base.pc_first >= 0x90a300 && ctx->base.pc_first < 0x90a800) || (ctx->base.pc_first >= 0x944400 && ctx->base.pc_first < 0x944500) || ctx->base.pc_first == 0x9219b2 || ctx->base.pc_first == 0xdbbfae || (ctx->base.pc_first >= 0x921000 && ctx->base.pc_first < 0x921200) || (ctx->base.pc_first >= 0x923000 && ctx->base.pc_first < 0x923800) || (ctx->base.pc_first >= 0xdc9e00 && ctx->base.pc_first < 0xdc9f00) || (ctx->base.pc_first >= 0x86b200 && ctx->base.pc_first < 0x86b400)) &&
               g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0) {
        gen_helper_egold_mem_source_address(tcg_env, addr, tcg_constant_i32(a->byte ? 1 : 2),
            tcg_constant_i32(ctx->pc), value);
    }''')
    # Compare only the actually executed selected decision operand across
    # the early path and B102. Keep bytes private and publish equality only.
    a="static bool trans_ALU_rd(DisasContext *ctx, arg_ALU_rd *a) {"
    s=once(s,a,a+r'''
    if ((ctx->pc == 0xdc9e62 || ctx->pc == 0x86b0dc) && a->op == ALU_CMP &&
        g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0)
        gen_helper_egold_decision_operand(ctx->write_bank,
            tcg_constant_i32(a->byte ? a->n : a->n * 2),
            tcg_constant_i32(a->byte ? 1 : 2), tcg_constant_i32(ctx->pc));
''')
    # Runtime source class for eight already confirmed CMPs, not operand
    # addresses, values or register indices. No second data access.
    a="static bool trans_ALU_rd(DisasContext *ctx, arg_ALU_rd *a) {"
    s=once(s,a,a+r'''
    if (egold_b102_selected_tb(ctx) && a->op == ALU_CMP &&
        (ctx->pc == 0x91ef8e || ctx->pc == 0x91ef96 ||
         ctx->pc == 0x91ef9e || ctx->pc == 0xdc91d4 || ctx->pc == 0xdc9e62 || ctx->pc == 0x86b0dc)) {
        gen_helper_egold_compare_source(tcg_env, tcg_constant_i32(ctx->pc),
            tcg_constant_i32(1), tcg_constant_i32(0), tcg_constant_i32(0));
    }
''')
    a="    TCGv_i32 b = load_direct_operand(ctx, extend_address(ctx, a->mem), a->byte);"
    s=once(s,a,r'''    TCGv_i32 addr = extend_address(ctx, a->mem);
    TCGv_i32 b = load_direct_operand(ctx, addr, a->byte);
    if (egold_b102_selected_tb(ctx) && a->op == ALU_CMP &&
        ctx->pc == 0x91efb4) {
        ShortOperand op = decode_reg(ctx, a->r);
        gen_helper_egold_compare_source(tcg_env, tcg_constant_i32(ctx->pc),
            tcg_constant_i32(op.is_gpr ? 1 : 2), tcg_constant_i32(1), addr);
    }''')
    a="static bool trans_ALU_ri(DisasContext *ctx, arg_ALU_ri *a) {"
    s=once(s,a,a+r'''
    if (egold_b102_selected_tb(ctx) && a->op == ALU_CMP &&
        (ctx->pc == 0xdc9382 || ctx->pc == 0xdc9e66)) {
        ShortOperand op = decode_reg(ctx, a->r);
        gen_helper_egold_compare_source(tcg_env, tcg_constant_i32(ctx->pc),
            tcg_constant_i32(op.is_gpr ? 1 : 2), tcg_constant_i32(0),
            tcg_constant_i32(0));
    }
''')
    # Identify only instruction categories at those fixed access sites.
    masks={"BSET":"1u << a->q","BCLR":"1u << a->q",
        "JB":"1u << (a->word >> 12)","JNB":"1u << (a->word >> 12)",
        "JBC":"1u << (a->word >> 12)","JNBS":"1u << (a->word >> 12)",
        "BFLDL":"a->word & 0xff","BFLDH":"a->word & 0xff00",
        "BMOV":"1u << ((a->word >> 8) & 15)","BMOVN":"1u << ((a->word >> 8) & 15)",
        "BOR":"1u << ((a->word >> 8) & 15)","BAND":"1u << ((a->word >> 8) & 15)",
        "BXOR":"1u << ((a->word >> 8) & 15)"}
    def annotate(m):
        name=m.group(1)
        if name not in masks and not name.startswith("MOV"):
            return m.group(0)
        mask=masks.get(name,"-1")
        return m.group(0)+f'\n    egold_mmio_insn(ctx, "{name}", {mask});'
    s,n=re.subn(r"static bool trans_([A-Z][A-Za-z0-9_]*)\(DisasContext \*ctx, arg_[A-Za-z0-9_]+ \*a\) \{",annotate,s)
    if n<20:
        raise RuntimeError("Unexpected translator source")
    p.write_text(s)

if __name__=="__main__":
    apply(Path(sys.argv[1]))
