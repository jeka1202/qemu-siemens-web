# SPDX-License-Identifier: MIT
"""Generate native decode tables from the exact portable decoder.

Input rows derive from the MIT Hex-Rays OakDSP module (LICENSE.hex-rays).
Only first-word dependent metadata is compiled into the table. Second words
and PC-relative displacements are resolved at run time. A second independent
input validates every generated row before it is emitted.
"""
from pathlib import Path
import sys
from decoder import decode, DecodeError, ALIASES, REG
from decode_table import REGISTER_NAMES

KINDS=("imm","reg","indirect","data-page","data-absolute","data-index","program",
       "swap","banke","cntx","dmod","eu")

def ident(s): return s.upper().replace("-","_")

def generate(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    entries=[]
    forms=set()
    for w in range(65536):
        try: a=decode(w,0,0)
        except DecodeError: continue
        b=decode(w,0xa55a,0x3210)
        c=decode(w,0x8123,0x9abc)
        assert (a.form,a.condition,a.context,a.words,a.nominal_cycles)==(b.form,b.condition,b.context,b.words,b.nominal_cycles)==(c.form,c.condition,c.context,c.words,c.nominal_cycles)
        assert len(a.operands)==len(b.operands)==len(c.operands)<=4
        forms.add(a.form)
        forms.add(a.mnemonic)
        ops=[]
        for x,y,z in zip(a.operands,b.operands,c.operands):
            assert (x.kind,x.reg,x.mode,x.signed)==(y.kind,y.reg,y.mode,y.signed)==(z.kind,z.reg,z.mode,z.signed)
            flags=int(x.signed)
            if x.value==y.value==z.value:
                pass
            elif y.value==(0xa55a-65536 if x.signed else 0xa55a) and z.value==(0x8123-65536 if x.signed else 0x8123) and x.value==0:
                flags|=2
            elif y.value==(x.value+0x3210)&0xffff and z.value==(x.value+0x9abc)&0xffff and x.kind=="program":
                flags|=4
            else:
                raise AssertionError((hex(w),x,y,z))
            ops.append((x.kind,x.reg,x.mode,flags,x.value&0xffff))
        entries.append((w,a,ops))
    h=["/* Generated, do not edit; MIT Hex-Rays-derived decode metadata. */",
        "#ifndef OAK_NATIVE_IDS_H","#define OAK_NATIVE_IDS_H",
        "enum OakForm { OAK_INVALID=0,"]
    h.extend(f" OAK_{ident(form)}," for form in sorted(forms))
    h.extend(["};","enum OakReg { OAK_REG_NONE=0,"])
    h.extend(f" OAK_REG_{name}," for name in REGISTER_NAMES)
    h.extend(["};","enum OakKind { OAK_KIND_NONE=0,"])
    h.extend(f" OAK_KIND_{ident(kind)}," for kind in KINDS)
    h.extend(["};","#endif"])
    (out/"oak_native_ids.h").write_text("\n".join(h)+"\n",encoding="utf-8")
    with (out/"oak_native_decode.inc").open("w",encoding="utf-8") as f:
        f.write("/* Generated from the MIT-licensed portable decoder. */\n")
        for w,a,ops in entries:
            parts=[]
            for kind,reg,mode,flags,value in ops:
                parts.append("{OAK_KIND_%s,OAK_REG_%s,%d,%d,0x%04x}"%(ident(kind),reg or "NONE",mode,flags,value))
            f.write("[0x%04x]={OAK_%s,OAK_%s,%d,%d,%d,%d,%d,{%s}},\n"%(w,ident(a.form),ident(a.mnemonic),a.condition,int(a.context),a.words,a.nominal_cycles,len(ops),",".join(parts) or "{0}"))
    with (out/"oak_native_names.inc").open("w",encoding="utf-8") as f:
        f.write("static const char *const oak_form_names[]={\\n[OAK_INVALID]=\"unknown\",\\n")
        for form in sorted(forms):f.write(f'[OAK_{ident(form)}]="{form}",\\n')
        f.write("};\\nstatic const char *const oak_reg_names[]={\\n[OAK_REG_NONE]=\"none\",\\n")
        for reg in REGISTER_NAMES:f.write(f'[OAK_REG_{reg}]="{reg}",\\n')
        f.write("};\\nstatic const char *const oak_kind_names[]={\\n[OAK_KIND_NONE]=\"none\",\\n")
        for kind in KINDS:f.write(f'[OAK_KIND_{ident(kind)}]="{kind}",\\n')
        f.write("};\\n")
    print("Native generated recognition patterns:",len(entries))

if __name__=="__main__": generate(sys.argv[1])
