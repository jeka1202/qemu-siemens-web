# SPDX-License-Identifier: MIT
"""Initial executable OakDSPCore reference subset (not a finished OAK78 SoC).
Separate word-addressed program and data buses; missing memory faults instead of
manufacturing ROM or responses. Only documented simple data/control instructions.
Unsupported operations stop before changing architectural state.
"""
from dataclasses import dataclass, field
try:
    from .decoder import decode, TruncatedInstruction, sx
except ImportError:
    from decoder import decode, TruncatedInstruction, sx

class ExecutionFault(RuntimeError): pass
class UnsupportedInstruction(ExecutionFault): pass

MASK = 0xffff
GPR = {"R0","R1","R2","R3","R4","R5","RB","SP","Y","X","SV"}
# AT75C DSP subsystem manual, status register 0/1/2 fields.
Z,M,N,V,C,E,L,R,IE = (1<<k for k in (11,10,9,8,7,6,5,4,1))

@dataclass
class WordMemory:
    words: dict[int,int] = field(default_factory=dict)
    writable: bool = True
    def read(self, address):
        address &= MASK
        if address not in self.words:
            raise ExecutionFault(f"unmapped word at {address:04x}")
        return self.words[address] & MASK
    def write(self, address, value):
        address &= MASK
        if not self.writable or address not in self.words:
            raise ExecutionFault(f"unmapped or readonly write at {address:04x}")
        self.words[address] = value & MASK

@dataclass
class Core:
    program: WordMemory
    data: WordMemory
    pc: int = 0
    cycles: int = 0
    regs: dict[str,int] = field(default_factory=lambda: {r:0 for r in sorted(GPR)})
    st0: int = 0
    st1: int = 0
    st2: int = 0

    def condition(self, cond):
        z,m,n,v,c,e,l,r=(bool(self.st0 & mask) for mask in (Z,M,N,V,C,E,L,R))
        iu0,iu1=bool(self.st2 & (1<<10)),bool(self.st2 & (1<<11))
        return (True,z,not z,not m and not z,not m,m,m or z,not n,
                v,c,e,l,not r,not iu0,iu0,iu1)[cond]

    def reg(self, name):
        if name not in GPR:
            raise UnsupportedInstruction(f"register {name} not implemented")
        return self.regs[name] & MASK

    def address(self, operand):
        if operand.kind=="data-page":
            return ((self.st1 & 0xff)<<8)|operand.value
        if operand.kind=="data-absolute":
            return operand.value & MASK
        if operand.kind=="data-index":
            return (self.reg("RB")+operand.value)&MASK
        if operand.kind=="indirect":
            # Post-increment/modulo/step will be implemented separately.
            if operand.mode in (0,4) and operand.reg in GPR:
                return self.reg(operand.reg)
        raise UnsupportedInstruction(f"unsupported address operand {operand}")

    def read_operand(self, operand):
        if operand.kind=="imm": return operand.value & MASK
        if operand.kind=="reg": return self.reg(operand.reg)
        return self.data.read(self.address(operand))

    def write_operand(self, operand, value):
        if operand.kind=="reg":
            self.reg(operand.reg) # validate before mutation
            self.regs[operand.reg]=value & MASK
        else:
            self.data.write(self.address(operand),value)

    def push(self,value):
        sp=(self.reg("SP")-1)&MASK
        self.data.write(sp,value)
        self.regs["SP"]=sp

    def peek_stack(self):
        return self.data.read(self.reg("SP"))

    def step(self):
        first=self.program.read(self.pc)
        try:
            insn=decode(first,pc=self.pc)
        except TruncatedInstruction:
            insn=decode(first,self.program.read((self.pc+1)&MASK),self.pc)
        m=insn.mnemonic
        op=insn.operands
        next_pc=(self.pc+insn.words)&MASK
        ticks=insn.nominal_cycles
        if m=="nop":
            pass
        elif m=="eint":
            self.st0 |= IE
        elif m=="dint":
            self.st0 &= ~IE
        elif m=="lpg":
            self.st1=(self.st1 & 0xff00)|(op[0].value & 0xff)
        elif m=="load" and len(op)==2 and op[1].reg=="PS":
            self.st1=(self.st1 & ~(3<<10))|((op[0].value & 3)<<10)
        elif m=="mov" and insn.form=="mov" and len(op)==2:
            source,dest=op
            # Only simple word registers and addressing modes, not accumulator,
            # status/ICR, pipeline-sensitive PC writes or external user registers.
            if source.kind=="reg" and dest.kind=="reg" and source.reg==dest.reg:
                raise UnsupportedInstruction("same register MOV not legal")
            val=self.read_operand(source)
            # AT75C MOV short immediate to Rn/Y/SV sign extends the 8-bit value.
            if source.kind=="imm" and insn.words==1:
                if dest.kind!="reg" or dest.reg not in GPR:
                    raise UnsupportedInstruction("unsupported short MOV destination")
                val=sx(val,8)
            self.write_operand(dest,val)
        elif m=="push":
            self.push(self.read_operand(op[0]))
        elif m=="pop":
            dst=op[0]
            if dst.kind!="reg" or dst.reg not in GPR or dst.reg=="SP":
                raise UnsupportedInstruction("unsupported POP destination")
            val=self.peek_stack()
            self.regs[dst.reg]=val
            self.regs["SP"]=(self.reg("SP")+1)&MASK
        elif m in ("br","brr","call","callr"):
            if len(op)!=1 or op[0].kind!="program":
                raise UnsupportedInstruction("unsupported branch operand")
            take=self.condition(insn.condition)
            if take:
                if m in ("call","callr"): self.push(next_pc)
                next_pc=op[0].value
            ticks=2+int(take) if m in ("br","call") else 2
        elif m in ("ret","rets"):
            take=m=="rets" or self.condition(insn.condition)
            if take:
                next_pc=self.peek_stack()
                extra=op[0].value if m=="rets" else 0
                self.regs["SP"]=(self.reg("SP")+1+extra)&MASK
            ticks=3 if take else 2
        else:
            raise UnsupportedInstruction(f"{m} execution not implemented")
        self.pc=next_pc & MASK
        self.cycles+=ticks
        return insn
