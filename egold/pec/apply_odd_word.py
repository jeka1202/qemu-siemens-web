#!/usr/bin/env python3
"""C166S PEC odd-word access based on physical C60 regression.
C166S performs the transfer to the aligned word address and reports
ILLOPA. Consume the transfer once, and retain normal completion IRQ
semantics. C166 PEC v1 retains its existing behavior.
"""
import argparse
from pathlib import Path

def edit(path,old,new):
    s=path.read_text()
    if s.count(old)!=1:raise RuntimeError("Pinned source anchor missing: "+str(path))
    path.write_text(s.replace(old,new,1))

def apply(root):
    p=root/"include/hw/ifx16/pec.h"
    edit(p,"    PEC_TRANSFER_MISALIGNED,","""    PEC_TRANSFER_MISALIGNED,
    /* C166S completed the aligned move, but raises ILLOPA after it. */
    PEC_TRANSFER_MISALIGNED_SERVED,
    PEC_TRANSFER_MISALIGNED_FINISHED,""")
    p=root/"hw/ifx16/pec/transfer.h"
    edit(p,"    bool increments_target;","    bool increments_target;\n    bool complete_odd_words;")
    edit(p,"/* Returns false without any effect when a word pointer is odd. */",
         "/* Reports word-pointer alignment; complete_odd_words makes an odd move\n * finish at even bus addresses before reporting false. */")
    p=root/"hw/ifx16/pec/transfer.c"
    edit(p,"""    if (!move->is_byte && ((source | target) & 1))
        return false;""","""    bool misaligned = !move->is_byte && ((source | target) & 1);
    if (misaligned) {
        if (!move->complete_odd_words)
            return false;
        /* Align the bus access; the actual pointer latches keep their low bit. */
        source_addr &= ~1u;
        target_addr &= ~1u;
    }""")
    edit(p,"    return true;\n}","    return !misaligned;\n}")
    p=root/"hw/ifx16/pec/pec-v2.c"
    edit(p,"        .increments_target = channel->pecc & PECv2_PECC0__INC_DST,",
         "        .increments_target = channel->pecc & PECv2_PECC0__INC_DST,\n        .complete_odd_words = true,")
    edit(p,"""    if (!pec_execute_move(&move))
        return PEC_TRANSFER_MISALIGNED;

    consume_count(channel);
    if (remaining_count(channel))
        return PEC_TRANSFER_SERVED;

    if (channel->pecc & PECv2_PECC0__CL) {
        switch_linked_channel(p, index);
        indicate_end(p, index);
        return PEC_TRANSFER_SERVED;
    }
    if (channel->pecc & PECv2_PECC0__EOPINT) {
        indicate_end(p, index);
        return PEC_TRANSFER_SERVED;
    }
    return PEC_TRANSFER_FINISHED;""","""    bool aligned = pec_execute_move(&move);
    enum PecTransferResult served = aligned ? PEC_TRANSFER_SERVED :
        PEC_TRANSFER_MISALIGNED_SERVED;

    consume_count(channel);
    if (remaining_count(channel))
        return served;

    if (channel->pecc & PECv2_PECC0__CL) {
        switch_linked_channel(p, index);
        indicate_end(p, index);
        return served;
    }
    if (channel->pecc & PECv2_PECC0__EOPINT) {
        indicate_end(p, index);
        return served;
    }
    return aligned ? PEC_TRANSFER_FINISHED : PEC_TRANSFER_MISALIGNED_FINISHED;""")
    p=root/"hw/ifx16/itc/itc.c"
    edit(p,"""    if (result != PEC_TRANSFER_SERVED)
        p->ic[node] |= ITC_IC_IR;
    itc_update(p);
    return result != PEC_TRANSFER_MISALIGNED;""","""    if (result != PEC_TRANSFER_SERVED &&
        result != PEC_TRANSFER_MISALIGNED_SERVED)
        p->ic[node] |= ITC_IC_IR;
    itc_update(p);
    return result == PEC_TRANSFER_SERVED || result == PEC_TRANSFER_FINISHED;""")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("qemu",type=Path);apply(p.parse_args().qemu)
