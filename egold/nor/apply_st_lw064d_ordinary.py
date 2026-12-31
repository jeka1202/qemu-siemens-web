#!/usr/bin/env python3
"""M58LW064D ordinary program behavior (datasheet pp14–15).
https://media.digikey.com/pdf/Data%20Sheets/ST%20Microelectronics%20PDFS/M58LW064D.pdf#page=14
Experimental switch for controlled comparisons, only this exact D profile
(ST 0020/0017, ordinary Intel command set). No factory/OTP/security state.
"""
from pathlib import Path
import sys
def apply(root):
    p=root/"hw/block/cfi-flash/intel.c"
    s=p.read_text()
    def replace(a,b):
        nonlocal s
        if s.count(a)!=1:raise RuntimeError("ST ordinary anchor "+a)
        s=s.replace(a,b,1)
    replace("static void cfi_intel_write_while_busy(CFIIntelPart *ip, uint32_t offset, uint64_t value) {",'''static bool st_lw064d_ordinary(const CFIFlashState *flash) {
    return flash->vid == 0x0020 && flash->pid[0] == 0x0017 &&
           flash->algorithm != P_ID_INTEL_PERFORMANCE &&
           g_strcmp0(g_getenv("EGOLD_ST_LW064D_ORDINARY"), "1") == 0;
}
static void st_lw064d_event(unsigned category) {
    qemu_log_mask(LOG_GUEST_ERROR,
        "egold-st-ordinary category=%u\\n", category);
}
static void cfi_intel_write_while_busy(CFIIntelPart *ip, uint32_t offset, uint64_t value) {''')
    replace('''            if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017)
                break;
            ip->cmd = 0;''','''            if (p->flash->vid == 0x0089 && p->flash->pid[0] == 0x0017)
                break;
            /* ST datasheet p14: active unsuspended P/E ignores FF. */
            if (st_lw064d_ordinary(p->flash)) {
                st_lw064d_event(0);
                break;
            }
            ip->cmd = 0;''')
    replace("    CFIIntelBuffer *buffer_entry = NULL;\n",'''    /* All data addresses in one aligned 32-byte write buffer (A5–A22).
     * The command/count address itself need only be in the same block. */
    if (st_lw064d_ordinary(p->flash) && ip->buffer_index != 0 &&
        (offset >> 5) != (ip->buffer[0].offset >> 5)) {
        st_lw064d_event(1);
        cfi_intel_buffer_abort(ip, offset);
        return;
    }
    CFIIntelBuffer *buffer_entry = NULL;
''')
    replace("                ip->buffer_size = words;",'''                if (st_lw064d_ordinary(p->flash) && words > 16) {
                    st_lw064d_event(2);
                    cfi_intel_buffer_abort(ip, offset);
                    break;
                }
                ip->buffer_size = words;''')
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
