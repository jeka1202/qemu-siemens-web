# SPDX-License-Identifier: MIT
# Copyright (c) 2025 Hex-Rays SA (instruction patterns and operand decoding)
# Portable adaptation; see LICENSE.hex-rays and decode_table.py.
"""IDA-independent decoder for the documented Atmel OakDSPCore ISA.

Word-addressed program memory; input words are already normalized to 16 bits.
Returns structured operands for an eventual ISA executor, not IDA analysis
heuristics. The exact PMB7850 OAK78 variant/ROM is not established.
"""
from dataclasses import dataclass
try:
    from .decode_table import ROWS, REGISTER_NAMES
except ImportError:
    from decode_table import ROWS, REGISTER_NAMES

class DecodeError(ValueError):
    pass

class TruncatedInstruction(DecodeError):
    pass

@dataclass(frozen=True)
class Operand:
    kind: str
    value: int = 0
    reg: str | None = None
    mode: int = 0
    signed: bool = False

@dataclass(frozen=True)
class Instruction:
    mnemonic: str
    form: str
    operands: tuple[Operand, ...]
    condition: int
    context: bool
    words: int
    nominal_cycles: int

REG = {name: i for i, name in enumerate(REGISTER_NAMES)}
MIX = 0x80000000
ALU = ("or","and","xor","add","alm_tst0","alm_tst1","cmp","sub",
       "alm_msu","addh","addl","subh","subl","sqr","sqra","cmpu")
ALB = ("set","rst","chng","addv","alb_tst0","alb_tst1","cmpv","subv")
MUL = ("mpy","mpysu","mac","macus","maa","macuu","macsu","maasu")
MOD = ("shr","shr4","shl","shl4","ror","rol","clr","mod_reserved",
       "not","neg","rnd","pacr","clrr","inc","dec","copy")
ALIASES = {"alm_tst0":"tst0","alm_tst1":"tst1","alb_tst0":"tst0",
           "alb_tst1":"tst1","alm_msu":"msu","br_u":"br","brr_u":"brr",
           "ret_u":"ret","reti_u":"reti","mov_eu":"mov"}

def bits(pattern):
    mask = code = 0
    for char in pattern:
        mask = (mask << 1) | int(char in "01")
        code = (code << 1) | int(char == "1")
    return mask, code

TABLE = tuple((bits(pattern), form, cycles, funcs) for pattern,form,cycles,funcs in ROWS)

def sx(value, width):
    value &= (1 << width)-1
    return value - (1 << width) if value & (1 << (width-1)) else value

def decode(first: int, second: int | None = None, pc: int = 0) -> Instruction:
    if not (0 <= first <= 0xffff and (second is None or 0 <= second <= 0xffff)
            and 0 <= pc <= 0xffff):
        raise ValueError("program address and words must be unsigned 16-bit")
    code = first | ((second or 0) << 16)
    for (mask, match), initial, cycles, funcs in TABLE:
        if (first & mask) != match:
            continue
        form, cond, context, words = initial, 0, False, 1
        operands = []
        def r(index):
            if not 0 <= index < REG["PAGE"]:
                raise DecodeError("invalid encoded register")
            operands.append(Operand("reg", reg=REGISTER_NAMES[index]))
        def imm(value, signed=False):
            operands.append(Operand("imm", value, signed=signed))
        def phrase(index, mode):
            operands.append(Operand("indirect", reg=REGISTER_NAMES[index], mode=mode))
        try:
            for func, field, param in funcs:
                shift = (field & -field).bit_length()-1 if field else 0
                v = (code & field) >> shift
                if func == "rrrrr":
                    index = (param & 0xff)+v if param & MIX else (param or v)
                    r(index)
                elif func == "sdirect":
                    operands.append(Operand("data-page", v & 0xff))
                elif func == "ldirect":
                    words += 1
                    operands.append(Operand("data-absolute", v & 0xffff))
                elif func in ("A","B"):
                    r(REG[func+"0"]+(v & 1))
                elif func == "mmnnn":
                    if (v & 7)>5: raise DecodeError("invalid pointer")
                    phrase(v & 7, (v >> 3)&3)
                elif func == "nnn":
                    r(v & 7)
                elif func == "ALU_ALM":
                    if param and v in (4,5): raise DecodeError("reserved ALU option")
                    form = ALU[v & (7 if param else 15)]
                elif func == "ALB":
                    form = ALB[v & 7]
                elif func == "MUL":
                    if param and v>3: raise DecodeError("reserved multiply option")
                    form = MUL[(v & (3 if param else 7)) << bool(param)]
                elif func == "MODA_B":
                    if v==7: raise DecodeError("reserved modification")
                    form = MOD[v & (7 if param else 15)]
                elif func == "s_Imm":
                    imm(sx(v,8) if form=="mpyi" else v, form=="mpyi")
                elif func == "s_ImmS":
                    imm(sx(v,param),True)
                elif func == "l_Imm":
                    words += 1
                    signed = form in ("maa","mac","macus","mpy","msu")
                    imm(sx(v,16) if signed else v & 0xffff,signed)
                elif func in ("rb_rel_short","rb_rel_long"):
                    long = func.endswith("long")
                    words += int(long)
                    operands.append(Operand("data-index", sx(v,16 if long else 7), reg="RB",signed=True))
                elif func == "Cond":
                    cond |= v & 15
                elif func == "xe_xt":
                    cond |= (4,3,6,5)[(v & 1)+(2 if param else 0)]
                elif func == "lim_xx":
                    r(REG[("A0","A0","A1","A1")[v&3]])
                    other = (None,"A1","A0",None)[v&3]
                    if other: r(REG[other])
                elif func == "rJ_rI":
                    i, j = v & 3, ((v & 4)>>2)+4
                    im,jm = (v>>3)&3,(v>>5)&3
                    if param:
                        phrase(i,im);phrase(j,jm)
                    else:
                        phrase(j,jm);phrase(i,im)
                elif func == "rI":
                    phrase(v & 3,(v>>2)&3)
                elif func == "AB":
                    r(REG[("B0","B1","A0","A1")[v&3]])
                elif func == "ABLH":
                    r(REG[("B0L","B0H","B1L","B1H","A0L","A0H","A1L","A1H")[v&7]])
                elif func == "indir_reg":
                    phrase(param+v,4)
                elif func == "laddr_pgm":
                    words += 1
                    operands.append(Operand("program", v & 0xffff))
                elif func == "addr_rel_pgm":
                    operands.append(Operand("program",(pc+1+sx(v,7)) & 0xffff))
                elif func == "ext_XX":
                    r(REG["EXT0"]+(v & 1)+((v & 4)>>1))
                elif func == "context":
                    context = bool(v)
                elif func in ("swap","banke","cntx","dmod","eu"):
                    operands.append(Operand(func,v & 15 if func in ("swap","banke") else v))
                else:
                    raise AssertionError(f"unported decoder callback {func}")
            if form in ("proc","null","mod_reserved"):
                raise DecodeError("reserved operation")
        except DecodeError:
            continue
        if words > 1 and second is None:
            raise TruncatedInstruction("instruction requires the next program word")
        return Instruction(ALIASES.get(form,form),form,tuple(operands),cond,context,words,cycles)
    raise DecodeError(f"unsupported or reserved Oak instruction 0x{first:04x}")

def decode_le(data: bytes, offset: int=0, pc: int=0) -> Instruction:
    if offset<0 or offset+2>len(data): raise TruncatedInstruction("missing first word")
    first = int.from_bytes(data[offset:offset+2],"little")
    second = int.from_bytes(data[offset+2:offset+4],"little") if offset+4<=len(data) else None
    return decode(first,second,pc)
