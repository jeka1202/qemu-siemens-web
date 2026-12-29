#!/usr/bin/env python3
"""C166S register-bank/address-page use delays measured on physical C60.
Guest CP writes become effective for GPR addressing on the third following
instruction; guest DPP writes become effective for address extension on
the second. Direct CSFR readback retains the programmed value; its timing
is not measured by the physical pointer-use tests. Debugger writes remain
immediate. A small staged queue supports back-to-back guest writes; the
precise overlap timing is a model hypothesis, separately regression tested.
"""
import argparse
from pathlib import Path
def edit(path,old,new):
    s=path.read_text()
    if s.count(old)!=1:raise RuntimeError("Pinned source anchor missing: "+str(path)+" "+old[:80])
    path.write_text(s.replace(old,new,1))

def apply(root):
    p=root/"target/c166/cpu.h"
    edit(p,"    bool pipelined_irqs;","    bool pipelined_irqs;\n    bool delayed_pointer_use;")
    edit(p,"    uint32_t dpp_base[4];","""    uint32_t dpp_base[4];
    uint32_t cp_pending_mask;
    uint32_t cp_pending_values[3];
    uint32_t dpp_pending_mask;
    uint32_t dpp_pending_older[4];
    uint32_t dpp_pending_newer[4];""")
    edit(p,"void c166_write_csfr(CPUC166State *env, uint32_t reg, uint32_t value);",
         """void c166_write_csfr(CPUC166State *env, uint32_t reg, uint32_t value);
void c166_write_guest_csfr(CPUC166State *env, uint32_t reg, uint32_t value);
void c166_advance_pointer_use(CPUC166State *env);""")
    p=root/"target/c166/cpu.c"
    edit(p,"        .pipelined_irqs = true,","        .pipelined_irqs = true, .delayed_pointer_use = true,")
    p=root/"target/c166/csfr.c"
    edit(p,"""void c166_set_cp(CPUC166State *env, uint32_t value) {
    env->cp = (value & 0x0FFE) | 0xF000;
    if (!(env->cp & 0x0E00))
        env->cp |= 0x0C00;
    c166_cpu_select_bank(env);
}""","""static uint32_t normalize_cp(uint32_t value) {
    value = (value & 0x0FFE) | 0xF000;
    if (!(value & 0x0E00))
        value |= 0x0C00;
    return value;
}

void c166_set_cp(CPUC166State *env, uint32_t value) {
    env->cp = normalize_cp(value);
    c166_cpu_select_bank(env);
}

void c166_advance_pointer_use(CPUC166State *env) {
    /* Slot zero is effective at this instruction's operand-read stage. */
    if (env->cp_pending_mask & 1)
        c166_set_cp(env, env->cp_pending_values[0]);
    env->cp_pending_values[0] = env->cp_pending_values[1];
    env->cp_pending_values[1] = env->cp_pending_values[2];
    env->cp_pending_mask >>= 1;
    for (unsigned i = 0; i < 4; ++i) {
        if (env->dpp_pending_mask & (1u << i))
            env->dpp_base[i] = env->dpp_pending_older[i];
        env->dpp_pending_older[i] = env->dpp_pending_newer[i];
    }
    env->dpp_pending_mask >>= 4;
}

void c166_write_guest_csfr(CPUC166State *env, uint32_t reg, uint32_t value) {
    if (env->model->delayed_pointer_use) {
        if (reg == C166_CP) {
            env->cp_pending_values[2] = normalize_cp(value);
            env->cp_pending_mask |= 4;
            return;
        }
        if (reg == C166_DPP0 || reg == C166_DPP1 ||
            reg == C166_DPP2 || reg == C166_DPP3) {
            unsigned i = (reg - C166_DPP0) / 2;
            env->dpp_pending_newer[i] = (value & C166_DPP_PN) << 14;
            env->dpp_pending_mask |= 1u << (i + 4);
            return;
        }
    }
    c166_write_csfr(env, reg, value);
}""")
    edit(p,"""        case C166_DPP3:
            return env->dpp_base[(reg - C166_DPP0) / 2] >> 14;""","""        case C166_DPP3: {
            unsigned i = (reg - C166_DPP0) / 2;
            if (env->dpp_pending_mask & (1u << (i + 4)))
                return env->dpp_pending_newer[i] >> 14;
            if (env->dpp_pending_mask & (1u << i))
                return env->dpp_pending_older[i] >> 14;
            return env->dpp_base[i] >> 14;
        }""")
    edit(p,"""        case C166_CP:
            return env->cp;""","""        case C166_CP:
            for (int i = 2; i >= 0; --i)
                if (env->cp_pending_mask & (1u << i))
                    return env->cp_pending_values[i];
            return env->cp;""")
    edit(p,"""        case C166_DPP3:
            env->dpp_base[(reg - C166_DPP0) / 2] = (value & C166_DPP_PN) << 14;
            break;""","""        case C166_DPP3: {
            unsigned i = (reg - C166_DPP0) / 2;
            env->dpp_pending_mask &= ~((1u << i) | (1u << (i + 4)));
            env->dpp_base[i] = (value & C166_DPP_PN) << 14;
            break;
        }""")
    edit(p,"""        case C166_CP:
            c166_set_cp(env, value);""","""        case C166_CP:
            env->cp_pending_mask = 0;
            c166_set_cp(env, value);""")
    edit(p,"    c166_write_csfr(env, mmio->reg, value);",
         """    if (current_cpu == env_cpu(env))
        c166_write_guest_csfr(env, mmio->reg, value);
    else
        c166_write_csfr(env, mmio->reg, value);""")
    p=root/"target/c166/helper.h"
    edit(p,"DEF_HELPER_3(write_csfr, void, env, i32, i32)",
         "DEF_HELPER_3(write_csfr, void, env, i32, i32)\nDEF_HELPER_1(pointer_use_advance, void, env)")
    p=root/"target/c166/op_helper.c"
    edit(p,"""void HELPER(write_csfr)(CPUC166State *env, uint32_t reg, uint32_t value) {
    BQL_LOCK_GUARD();
    c166_write_csfr(env, reg, value);
}""","""void HELPER(write_csfr)(CPUC166State *env, uint32_t reg, uint32_t value) {
    BQL_LOCK_GUARD();
    c166_write_guest_csfr(env, reg, value);
}

void HELPER(pointer_use_advance)(CPUC166State *env) {
    BQL_LOCK_GUARD();
    c166_advance_pointer_use(env);
}""")
    p=root/"target/c166/translate.c"
    edit(p,"""        case C166_DPP3:
            tcg_gen_andi_i32(field, value, C166_DPP_PN);""","""        case C166_DPP3:
            if (ctx->env->model->delayed_pointer_use) {
                gen_helper_write_csfr(tcg_env, tcg_constant_i32(reg), value);
                break;
            }
            tcg_gen_andi_i32(field, value, C166_DPP_PN);""")
    edit(p,"    ctx->is_psw_written = false;",
         """    if (ctx->env->model->delayed_pointer_use &&
        !(base->tb->flags & C166_TB_ODD_WORD)) {
        TCGv_i32 pending = tcg_temp_new_i32();
        TCGLabel *skip = gen_new_label();
        tcg_gen_or_i32(pending, load_env(offsetof(CPUC166State, cp_pending_mask)),
                       load_env(offsetof(CPUC166State, dpp_pending_mask)));
        tcg_gen_brcondi_i32(TCG_COND_EQ, pending, 0, skip);
        gen_helper_pointer_use_advance(tcg_env);
        gen_set_label(skip);
    }
    ctx->is_psw_written = false;""")
    p=root/"target/c166/machine.c"
    edit(p,'    .name = "cpu",\n    .version_id = 3,','    .name = "cpu",\n    .version_id = 4,')
    edit(p,"        VMSTATE_UINT8_V(env.irq_software_vector, C166CPU, 3),",
         """        VMSTATE_UINT8_V(env.irq_software_vector, C166CPU, 3),
        VMSTATE_UINT32_V(env.cp_pending_mask, C166CPU, 4),
        VMSTATE_UINT32_ARRAY_V(env.cp_pending_values, C166CPU, 3, 4),
        VMSTATE_UINT32_V(env.dpp_pending_mask, C166CPU, 4),
        VMSTATE_UINT32_ARRAY_V(env.dpp_pending_older, C166CPU, 4, 4),
        VMSTATE_UINT32_ARRAY_V(env.dpp_pending_newer, C166CPU, 4, 4),""")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
