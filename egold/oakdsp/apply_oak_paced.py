#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Optional paced native Oak execution.
Physical C60 dsp-hw.c polls flags after host pulse and reset; previous
cooperative engine can finish an entire original-ROM command in zero
virtual time. Execute at most eight instructions per scheduled quantum,
charge actual core cycles before the next quantum. Not cycle-accurate
within a quantum; keep old engine default for comparison.
"""
from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(path,pairs):
    p=root/path;s=p.read_text()
    for a,b in pairs:
        if s.count(a)!=1:raise RuntimeError((path,a,s.count(a)))
        s=s.replace(a,b,1)
    p.write_text(s)
base="hw/ifx16/mailbox/"
edit(base+"pmb7850_oak_bridge.h",[
    ("    bool enabled, failed, mask_rom, startup_reported, running;",
     "    bool enabled, failed, mask_rom, startup_reported, running;\n    bool paced, pace_dispatch;\n    int64_t pace_not_before_ns;"),
])
edit(base+"pmb7850_oak_bridge.c",[
    ("static void run_timer(void *opaque){pmb7850_oak_run(opaque);}",
     """static void run_timer(void *opaque){
    Pmb7850OakBridge *s=opaque;
    s->pace_dispatch=true;
    pmb7850_oak_run(s);
    s->pace_dispatch=false;
}
static int64_t cycle_delay(Pmb7850OakBridge *s,uint64_t cycles){
    uint64_t hz=real_clock(s,false);
    return MAX(1,(cycles*1000000000ULL+hz-1)/hz);
}"""),
    ("s->last_module_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);s->module_remainder=0;",
     "s->last_module_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);s->module_remainder=0;\n        s->pace_not_before_ns=s->last_module_ns;s->pace_dispatch=false;"),
    ("        uint64_t start=s->real->cpu.cycles;\n        for(uint32_t n=0;n<s->step_limit;n++) {",
     """        if(s->paced){
            int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
            if(!s->pace_dispatch){
                if(!s->real->stopped&&!rom_wait(s->real))
                    timer_mod_anticipate_ns(s->timer,MAX(now+1,s->pace_not_before_ns));
                else if(modules_running(s))
                    timer_mod_anticipate_ns(s->timer,now+100000);
                s->running=false;
                return;
            }
            if(now<s->pace_not_before_ns){
                timer_mod(s->timer,s->pace_not_before_ns);
                s->running=false;
                return;
            }
        }
        uint64_t start=s->real->cpu.cycles;
        uint32_t limit=s->paced?MIN(s->step_limit,8):s->step_limit;
        for(uint32_t n=0;n<limit;n++) {"""),
    ("                if(modules_running(s))timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+100000);",
     """                if(s->paced&&s->real->cpu.cycles>start)
                    s->pace_not_before_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+
                        cycle_delay(s,s->real->cpu.cycles-start);
                if(modules_running(s))timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+100000);"""),
    ("        uint64_t hz=real_clock(s,false);\n        int64_t ns=MAX(1,(cycles*1000000000ULL+hz-1)/hz);\n        timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+ns);",
     """        int64_t ns=cycle_delay(s,cycles);
        int64_t next=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+ns;
        if(s->paced)s->pace_not_before_ns=next;
        timer_mod(s->timer,next);"""),
])
edit(base+"pmb7850_mailbox.c",[
    ('    DEFINE_PROP_BOOL("egold-oak-mask-rom", Pmb7850Mailbox, oak.mask_rom, false),',
     '    DEFINE_PROP_BOOL("egold-oak-mask-rom", Pmb7850Mailbox, oak.mask_rom, false),\n    DEFINE_PROP_BOOL("egold-oak-paced", Pmb7850Mailbox, oak.paced, false),'),
])
