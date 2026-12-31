#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Observe actual C166 division classes only, not operands or results.
Earlier physical corpus differences were invalid/overflow cases. Determine
whether those instruction classes are even present before C55's error.
"""
from pathlib import Path
import sys
p=Path(sys.argv[1])/"target/c166/op_helper.c"
s=p.read_text()
for inc in ('#include "qemu/log.h"','#include "qemu/timer.h"'):
    if inc not in s:s=s.replace('#include "qemu/osdep.h"','#include "qemu/osdep.h"\n'+inc,1)
a="static void execute_muldiv(CPUC166State *env, enum C166MuldivOp op, uint32_t a, uint32_t b) {\n    uint32_t md = deposit32(env->mdl, 16, 16, env->mdh);"
assert s.count(a)==1
s=s.replace(a,a+r'''

    if(g_strcmp0(g_getenv("EGOLD_DIVISION_OBSERVE"),"1")==0){
        unsigned form=0,category=0;
        switch(op){
        case C166_DIV:form=1;break;
        case C166_DIVU:form=2;break;
        case C166_DIVL:form=3;break;
        case C166_DIVLU:form=4;break;
        default:break;
        }
        if(form){
            if(!(uint16_t)a)category=1;
            else if(form==1){
                if((int16_t)env->mdl==INT16_MIN&&(int16_t)a==-1)category=2;
            }else if(form==3){
                int64_t q=(int64_t)(int32_t)md/(int16_t)a;
                if(q<INT16_MIN||q>INT16_MAX)category=2;
            }else if(form==4&&md/(uint16_t)a>UINT16_MAX)category=2;
            static uint64_t counts[5][3];
            uint64_t count=++counts[form][category];
            if(count<=8||(count&(count-1))==0)
                qemu_log_mask(LOG_GUEST_ERROR,
                    "egold-c166-division ns=%" PRId64 " form=%u category=%u count=%" PRIu64 "\n",
                    qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),form,category,count);
        }
    }
''',1)
p.write_text(s)
