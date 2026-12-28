#!/usr/bin/env python3
"""PMB7850/C166S interrupt sampling experiment, based on physical C60 ITC tests.
Ordinary IRQ only: 4 instruction opportunities after IEN becomes enabled with
a pending request; 2 after RETI or newly deliverable request. Only the first
two counts are measured by the physical multi-pending test; the late request
delay is the minimal measured-model hypothesis that allows the physical
BSET IR / immediately BCLR IEN cancellation. Do not change traps or PEC.
"""
import argparse
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError("Pinned source anchor missing: "+a)
    return s.replace(a,b,1)

def apply(root):
    p=root/"target/c166/cpu.h";s=p.read_text()
    s=once(s,"#define C166_TB_ODD_WRITE 0x100","#define C166_TB_ODD_WRITE 0x100\n#define C166_TB_IRQ_DELAY 0x200")
    s=once(s,"    bool delays_sp_trap;","    bool delays_sp_trap;\n    bool pipelined_irqs;")
    s=once(s,"    uint32_t delayed_tfr_insns;","    uint32_t delayed_tfr_insns;\n\n    /* Ordinary IRQ sampling delay; never defers traps or PEC. */\n    uint32_t irq_delay_insns;\n    bool irq_delay_armed;")
    p.write_text(s)
    p=root/"target/c166/cpu.c";s=p.read_text()
    s=once(s,".jumps_before_overflow_trap = true, .delays_sp_trap = true, .completes_odd_words = true,",
           ".jumps_before_overflow_trap = true, .delays_sp_trap = true, .completes_odd_words = true,\n        .pipelined_irqs = true,")
    s=once(s,"    uint32_t flags = env->ext_state | env->odd_word_flags;",
           "    uint32_t flags = env->ext_state | env->odd_word_flags;\n    if (env->irq_delay_insns)\n        flags |= C166_TB_IRQ_DELAY;")
    p.write_text(s)
    p=root/"target/c166/csfr.c";s=p.read_text()
    s=once(s,"    env->psw_control = control;\n    c166_set_psw_flags(env, value);",'''    /* A guest write can apply PSW before the execution interrupt hook.
     * Sample the actual IEN transition here, not only when the hook runs. */
    if (env->model->pipelined_irqs && env->power_state == C166_POWER_RUN &&
        !(env->psw_control & C166_PSW_IEN) && (control & C166_PSW_IEN) &&
        env->irq.is_pending && !env->irq.is_pec &&
        env->irq.level > ((control & C166_PSW_ILVL) >> C166_PSW_ILVL_SHIFT)) {
        env->irq_delay_armed = true;
        env->irq_delay_insns = 4;
    }
    env->psw_control = control;
    c166_set_psw_flags(env, value);''')
    p.write_text(s)
    p=root/"target/c166/interrupt.c";s=p.read_text()
    s=once(s,"/* Signals the execution loop when the core has to leave the instruction stream. */",'''static bool ordinary_irq_pipeline(const CPUC166State *env) {
    return env->model->pipelined_irqs && env->power_state == C166_POWER_RUN &&
           !env->irq.is_pec && is_irq_deliverable(env);
}

static void reset_irq_pipeline(CPUC166State *env) {
    env->irq_delay_insns = 0;
    env->irq_delay_armed = false;
}

/* Signals the execution loop when the core has to leave the instruction stream. */''')
    s=once(s,"    bool has_request = env->is_psw_pending || is_trap_waiting || is_irq_deliverable(env);",
           "    bool has_request = env->is_psw_pending || is_trap_waiting || is_irq_deliverable(env);\n\n    if (!ordinary_irq_pipeline(env))\n        reset_irq_pipeline(env);")
    s=once(s,"    C166_IRQ_CONTROLLER_GET_CLASS(controller)->acknowledge(controller);",
           "    reset_irq_pipeline(env);\n    C166_IRQ_CONTROLLER_GET_CLASS(controller)->acknowledge(controller);")
    s=once(s,"        } else if (!is_irq_deliverable(env)) {",
           "        } else if (!is_irq_deliverable(env) ||\n                   (ordinary_irq_pipeline(env) && env->irq_delay_insns)) {")
    s=once(s,"    c166_commit_pending_psw(env);\n\n    if (env->delayed_tfr_insns",
           '''    bool ien_was_set = env->psw_control & C166_PSW_IEN;
    c166_commit_pending_psw(env);

    if (!ordinary_irq_pipeline(env)) {
        reset_irq_pipeline(env);
    } else if (!env->irq_delay_armed) {
        env->irq_delay_armed = true;
        env->irq_delay_insns = ien_was_set ? 2 : 4;
    }

    if (env->delayed_tfr_insns''')
    s=once(s,"    accept_requests(env);\n    return true;",
           '''    if (env->irq_delay_insns &&
        deliverable_trap_class(env) == C166_TRAP_CLASS_NONE) {
        /* Count only executed guest instructions. The TB flag below consumes
         * a single opportunity even on a branch back to its own PC. */
        postpone_requests(cs, 1);
        return false;
    }
    accept_requests(env);
    return true;''')
    s=once(s,"    c166_set_psw(env, psw);\n    if (ip & 1)",
           '''    c166_set_psw(env, psw);
    if (ordinary_irq_pipeline(env)) {
        env->irq_delay_armed = true;
        env->irq_delay_insns = 2;
    } else {
        reset_irq_pipeline(env);
    }
    if (ip & 1)''')
    p.write_text(s)
    p=root/"target/c166/translate.c";s=p.read_text()
    s=once(s,"    ctx->pc = ctx->next_pc;\n    ctx->next_ext_state = advance_ext_state(ctx->ext_state);",
           '''    if (base->tb->flags & C166_TB_IRQ_DELAY) {
        TCGv_i32 left = load_env(offsetof(CPUC166State, irq_delay_insns));
        TCGv_i32 next = tcg_temp_new_i32();
        tcg_gen_subi_i32(next, left, 1);
        tcg_gen_movcond_i32(TCG_COND_NE, next, left, tcg_constant_i32(0), next, left);
        tcg_gen_st_i32(next, tcg_env, offsetof(CPUC166State, irq_delay_insns));
    }

    ctx->pc = ctx->next_pc;
    ctx->next_ext_state = advance_ext_state(ctx->ext_state);''')
    p.write_text(s)
    p=root/"target/c166/machine.c";s=p.read_text()
    s=once(s,'    .name = "cpu",\n    .version_id = 1,','    .name = "cpu",\n    .version_id = 2,')
    s=once(s,"        VMSTATE_BOOL(is_nmi_active, C166CPU),",
           "        VMSTATE_BOOL(is_nmi_active, C166CPU),\n        VMSTATE_UINT32_V(env.irq_delay_insns, C166CPU, 2),\n        VMSTATE_BOOL_V(env.irq_delay_armed, C166CPU, 2),")
    p.write_text(s)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=Path)
    apply(p.parse_args().qemu)
