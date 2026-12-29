#!/usr/bin/env python3
"""Physical C60 software-request sampling across locked sequences.
A newly set software IR while already eligible samples after four following
instructions, for ordinary IRQ and PEC. Keep existing external-event and
IEN/RETI policies; do not delay hardware traps or hardware-triggered PEC.
The marker belongs to the currently eligible winning vector and is canceled
when it ceases to be eligible. This is instruction sampling, not exact cycles.
"""
import argparse
from pathlib import Path
def edit(path,old,new):
    s=path.read_text()
    if s.count(old)!=1:raise RuntimeError("Pinned source anchor missing: "+str(path)+" "+old[:80])
    path.write_text(s.replace(old,new,1))

def apply(root):
    p=root/"target/c166/cpu.h"
    edit(p,"    /* Ordinary IRQ sampling delay; never defers traps or PEC. */",
         "    /* Instruction sampling delay; ordinary IRQ and explicitly raised software PEC. */")
    edit(p,"    bool irq_delay_armed;","    bool irq_delay_armed;\n    bool irq_software_delay;\n    uint8_t irq_software_vector;")
    edit(p,"void c166_cpu_set_irq_request(C166CPU *cpu, const C166IrqRequest *request);",
         "void c166_cpu_set_irq_request(C166CPU *cpu, const C166IrqRequest *request);\nvoid c166_cpu_note_software_irq(C166CPU *cpu, uint8_t vector);")
    p=root/"target/c166/cpu.c"
    edit(p,"""void c166_cpu_set_irq_request(C166CPU *cpu, const C166IrqRequest *request) {
    cpu->env.irq = *request;""","""void c166_cpu_set_irq_request(C166CPU *cpu, const C166IrqRequest *request) {
    CPUC166State *env = &cpu->env;
    if (env->irq_software_delay &&
        (!request->is_pending || request->vector != env->irq_software_vector)) {
        env->irq_software_delay = false;
        env->irq_delay_armed = false;
        env->irq_delay_insns = 0;
    }
    cpu->env.irq = *request;""")
    p=root/"target/c166/interrupt.c"
    edit(p,"""static bool ordinary_irq_pipeline(const CPUC166State *env) {
    return env->model->pipelined_irqs && env->power_state == C166_POWER_RUN &&
           !env->irq.is_pec && is_irq_deliverable(env);
}""","""static bool ordinary_irq_pipeline(const CPUC166State *env) {
    return env->model->pipelined_irqs && env->power_state == C166_POWER_RUN &&
           (!env->irq.is_pec || (env->irq_software_delay &&
            env->irq.vector == env->irq_software_vector)) && is_irq_deliverable(env);
}

/* The ITC calls this only on a rising software IR for its winning node.
 * The BSET instruction itself is not one of the four following slots. */
void c166_cpu_note_software_irq(C166CPU *cpu, uint8_t vector) {
    CPUC166State *env = &cpu->env;
    if (!env->model->pipelined_irqs || env->power_state != C166_POWER_RUN ||
        !is_irq_deliverable(env) || env->irq.vector != vector)
        return;
    env->irq_software_delay = true;
    env->irq_software_vector = vector;
    env->irq_delay_armed = true;
    env->irq_delay_insns = 4;
}""")
    edit(p,"""    env->irq_delay_insns = 0;
    env->irq_delay_armed = false;
}""","""    env->irq_delay_insns = 0;
    env->irq_delay_armed = false;
    env->irq_software_delay = false;
}""")
    edit(p,"""static void execute_pec_transfer(CPUC166State *env) {
    C166IrqController *controller = env_archcpu(env)->irq_controller;

    if (!C166_IRQ_CONTROLLER_GET_CLASS(controller)->transfer(controller))""",
         """static void execute_pec_transfer(CPUC166State *env) {
    C166IrqController *controller = env_archcpu(env)->irq_controller;

    /* A completed PEC consumes the sampled software request; peripheral
     * activity during the move can produce a different request. */
    reset_irq_pipeline(env);
    if (!C166_IRQ_CONTROLLER_GET_CLASS(controller)->transfer(controller))""")
    p=root/"hw/ifx16/itc/itc.c"
    edit(p,"""static void itc_write(Ifx16Module *module, uint32_t offset, uint32_t value) {
    C166Itc *p = C166_ITC(module);

    if (offset >= ITC_BNKSEL_BASE) {""",
         """static void itc_write(Ifx16Module *module, uint32_t offset, uint32_t value) {
    C166Itc *p = C166_ITC(module);
    int software_node = -1;

    if (offset >= ITC_BNKSEL_BASE) {""")
    edit(p,"""        p->ic[offset / 2] = value & ITC_IC_MASK;
    }
    itc_update(p);
}""","""        uint32_t node = offset / 2;
        if ((value & ITC_IC_IR) && !(p->ic[node] & ITC_IC_IR))
            software_node = node;
        p->ic[node] = value & ITC_IC_MASK;
    }
    itc_update(p);
    if (software_node >= 0)
        c166_cpu_note_software_irq(p->cpu, software_node);
}""")
    p=root/"target/c166/machine.c"
    edit(p,'    .name = "cpu",\n    .version_id = 2,','    .name = "cpu",\n    .version_id = 3,')
    edit(p,"        VMSTATE_BOOL_V(env.irq_delay_armed, C166CPU, 2),",
         "        VMSTATE_BOOL_V(env.irq_delay_armed, C166CPU, 2),\n        VMSTATE_BOOL_V(env.irq_software_delay, C166CPU, 3),\n        VMSTATE_UINT8_V(env.irq_software_vector, C166CPU, 3),")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
