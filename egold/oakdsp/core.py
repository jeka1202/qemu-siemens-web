# SPDX-License-Identifier: MIT
"""Initial executable OakDSPCore reference subset (not a finished OAK78 SoC).
Separate word-addressed program and data buses; missing memory faults instead of
manufacturing ROM or responses. Only documented data/control and arithmetic subsets.
Unsupported operations stop before changing architectural state.
"""
from dataclasses import dataclass, field
try:
    from .decoder import decode, TruncatedInstruction, sx
    from . import alu, daau, pcu
except ImportError:
    from decoder import decode, TruncatedInstruction, sx
    import alu, daau, pcu

class ExecutionFault(RuntimeError): pass
class UnsupportedInstruction(ExecutionFault): pass

MASK = 0xffff
GPR = {"R0","R1","R2","R3","R4","R5","RB","SP","Y","X","SV","CFGI","CFGJ","LC"}
STATUS = {"ST0","ST1","ST2"}
# AT75C DSP subsystem manual, status register 0/1/2 fields.
Z,M,N,V,C,E,L,R,IE = (1<<k for k in (11,10,9,8,7,6,5,4,1))

@dataclass
class WordMemory:
    words: dict[int,int] = field(default_factory=dict)
    writable: bool = True
    writable_addresses: set[int] | None = None
    def read(self, address):
        address &= MASK
        if address not in self.words:
            raise ExecutionFault(f"unmapped word at {address:04x}")
        return self.words[address] & MASK
    def write(self, address, value):
        address &= MASK
        if (not self.writable or address not in self.words or
                (self.writable_addresses is not None and address not in self.writable_addresses)):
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
    acc: dict[str,int] = field(default_factory=lambda: {a:0 for a in ("A0","A1","B0","B1")})
    product: int = 0
    alternate: dict[str,int] = field(default_factory=lambda: {r:0 for r in ("R0","R1","R4","CFGI")})
    irq_frames: list[tuple[int,int,bool]] = field(default_factory=list)
    loops: pcu.Loops = field(default_factory=pcu.Loops)
    context_shadow: tuple[int,int,int] | None = None
    context_owner: int | None = None
    shadow_page: int = 0
    icr_config: int = 0
    icr_active: int = 0
    icr_pending: int | None = None
    _icr_written: bool = field(default=False,init=False,repr=False)
    _post: dict[str,int] = field(default_factory=dict,init=False,repr=False)
    delayed_pc: tuple[int,int] | None = None

    def condition(self, cond):
        z,m,n,v,c,e,l,r=(bool(self.st0 & mask) for mask in (Z,M,N,V,C,E,L,R))
        iu0,iu1=bool(self.st2 & (1<<10)),bool(self.st2 & (1<<11))
        return (True,z,not z,not m and not z,not m,m,m or z,not n,
                v,c,e,l,not r,not iu0,iu0,iu1)[cond]

    def reg(self, name):
        if name=="LC": return self.loops.lc()
        if name=="REPC": return self.loops.repc()
        if name=="ICR":
            value=self.icr_config|self.loops.icr_loop_bits()
            if len(self.loops.blocks)==1:
                b=self.loops.blocks[0]
                if b.owner==len(self.irq_frames) and b.last==self.pc and b.count==0:
                    value&=~0x10
            return value
        if name in STATUS: return getattr(self,name.lower())&MASK
        if name not in GPR:
            raise UnsupportedInstruction(f"register {name} not implemented")
        return self.regs[name] & MASK

    def write_reg(self,name,value):
        value &= MASK
        self.reg(name)
        if name=="LC":
            self.loops.write_lc(value)
        elif name=="ICR":
            if value&0x10 and self.loops.blocks:
                b=self.loops.blocks[-1]
                if b.owner==len(self.irq_frames) and b.last-2<=self.pc<=b.last:
                    raise UnsupportedInstruction("ICR loop clear in deferred pipeline window")
                self.loops.clear_blocks()
            self.icr_config=value&0xf
            self.icr_pending=self.icr_config
            self._icr_written=True
        elif name=="REPC":
            raise UnsupportedInstruction("REPC is read-only")
        elif name=="ST0":
            self.st0=value
            self.acc["A0"]=(self.accumulator("A0")&0xffffffff)|((value>>12)<<32)
        elif name=="ST1":
            self.st1=value&0xfcff
            self.acc["A1"]=(self.accumulator("A1")&0xffffffff)|((value>>12)<<32)
        elif name=="ST2":
            # Pending and user-input pin fields are read-only.
            self.st2=(self.st2&0xec00)|(value&0x03ff)
        else:
            self.regs[name]=value

    def modified_pointer(self,name,mode,disable_modulo=False):
        if name not in ("R0","R1","R2","R3","R4","R5"):
            raise UnsupportedInstruction("invalid address modifier register")
        index=int(name[1])
        try:
            return daau.modify(self.reg(name),mode,self.reg("CFGJ" if index>=4 else "CFGI"),
                               not disable_modulo and bool(self.st2&(1<<index)))
        except ValueError as e:
            raise UnsupportedInstruction(str(e)) from e

    def address(self, operand):
        if operand.kind=="data-page":
            return ((self.st1 & 0xff)<<8)|operand.value
        if operand.kind=="data-absolute":
            return operand.value & MASK
        if operand.kind=="data-index":
            return (self.reg("RB")+operand.value)&MASK
        if operand.kind=="indirect":
            if operand.mode in (0,4) and operand.reg in GPR:
                return self.reg(operand.reg)
            if operand.mode in (1,2,3):
                if operand.reg in self._post:
                    raise UnsupportedInstruction("duplicate pointer modification")
                self._post[operand.reg]=self.modified_pointer(operand.reg,operand.mode)
                return self.reg(operand.reg)
        raise UnsupportedInstruction(f"unsupported address operand {operand}")

    def read_operand(self, operand):
        if operand.kind=="imm": return operand.value & MASK
        if operand.kind=="reg": return self.reg(operand.reg)
        return self.data.read(self.address(operand))

    def write_operand(self, operand, value):
        if operand.kind=="reg":
            self.write_reg(operand.reg,value)
        else:
            self.data.write(self.address(operand),value)

    def accumulator(self,name):
        if name not in self.acc:
            raise UnsupportedInstruction(f"invalid accumulator {name}")
        return self.acc[name]&alu.MASK36

    def put_acc(self,name,value):
        self.accumulator(name)
        value &= alu.MASK36
        self.acc[name]=value
        # A0E and A1E are the extension nibbles of ST0 and ST1.
        if name=="A0": self.st0=(self.st0&0x0fff)|((value>>32)<<12)
        elif name=="A1": self.st1=(self.st1&0x0fff)|((value>>32)<<12)

    def product_value(self,aligned=False):
        return alu.shifted_product(self.product,(self.st1>>10)&3,aligned)

    def bus_word(self,operand):
        if operand.kind=="reg" and operand.reg and operand.reg[:2] in self.acc and operand.reg[-1] in "LH":
            return alu.accumulator_bus(self.accumulator(operand.reg[:2]),
                                       operand.reg.endswith("H"),bool(self.st0&alu.SAT))
        return self.read_operand(operand),False

    def move(self,insn):
        source,dest=insn.operands
        sr=source.reg if source.kind=="reg" else None
        dr=dest.reg if dest.kind=="reg" else None
        if sr is not None and sr==dr:
            raise UnsupportedInstruction("same register MOV not legal")
        if (source.kind=="indirect" and source.mode in (1,2,3) and source.reg==dr) or (dest.kind=="indirect" and dest.mode in (1,2,3) and dest.reg==sr):
            raise UnsupportedInstruction("post-modifying MOV to/from its own pointer")
        if sr in self.acc or sr=="P":
            if dr not in self.acc or (sr=="P" and dr not in ("A0","A1")):
                raise UnsupportedInstruction("unsupported full accumulator/product move")
            value=self.product_value() if sr=="P" else self.accumulator(sr)
            self.st0=alu.update_flags(self.st0,value)
            self.put_acc(dr,value)
            return
        value,limited=self.bus_word(source)
        if source.kind=="imm" and insn.words==1:
            if dr=="ICR":
                value&=0x1f
            elif dr in GPR or (dr and dr[:2] in self.acc and dr.endswith("H")):
                value=sx(value,8)&MASK
            elif not (dr and dr[:2] in self.acc and dr.endswith("L")):
                raise UnsupportedInstruction("unsupported short MOV destination")
        if dr in self.acc:
            value=alu.signed(value,16)&alu.MASK36
            self.st0=alu.update_flags(self.st0,value)
            self.put_acc(dr,value)
        elif dr and dr[:2] in self.acc and dr[-1] in "LH":
            # Normal accumulator-half moves clear the other half. The EU
            # variant has distinct semantics and stays explicitly unsupported.
            if dr.endswith("H"):
                value=(alu.signed(value,16)<<16)&alu.MASK36
            else:
                value &= MASK
            self.put_acc(dr[:2],value)
        else:
            self.write_operand(dest,value)
        if limited: self.st0|=L

    def arith_operand(self,operand,insn,operation):
        name=operand.reg if operand.kind=="reg" else None
        if name in ("A0","A1"):
            if operation in ("addh","addl","subh","subl","cmpu"):
                raise UnsupportedInstruction("wide operand not valid for this instruction")
            return self.accumulator(name),True
        if name=="P":
            if operation in ("addh","addl","subh","subl","cmpu"):
                raise UnsupportedInstruction("product operand not valid for this instruction")
            return self.product_value(),True
        # Only documented plain word operands; accumulator-half transfers
        # with operation-specific saturation remain outside this subset.
        value=self.read_operand(operand)&MASK
        if operation in ("or","xor","and","addl","subl","cmpu"):
            return value,False
        if operand.kind=="imm" and insn.words==1:
            return value,False
        value=alu.signed(value,16)
        if operation in ("addh","subh"): value <<=16
        return value,False

    def arithmetic(self,insn):
        source,dest=insn.operands
        if dest.kind!="reg" or dest.reg not in ("A0","A1"):
            raise UnsupportedInstruction("invalid arithmetic destination")
        if source.kind=="reg" and source.reg==dest.reg:
            raise UnsupportedInstruction("same accumulator arithmetic forbidden")
        op=insn.mnemonic
        a=self.accumulator(dest.reg)
        b,wide=self.arith_operand(source,insn,op)
        if op in ("and","or","xor"):
            if op=="and":
                result=a&b
                # short AND masks the low byte, preserves bits 15..8 in
                # destination, but flags reflect the low-byte ALU result.
                self.st0=alu.update_flags(self.st0,result,Z|M|E)
                if source.kind=="imm" and insn.words==1:
                    result=(result&0xff)|(a&0xff00)
            else:
                result=a|b if op=="or" else a^b
                self.st0=alu.update_flags(self.st0,result)
        else:
            result,self.st0=alu.addsub(self.st0,a,b,op in ("sub","subh","subl","cmp","cmpu"))
        if op not in ("cmp","cmpu"):
            self.put_acc(dest.reg,result)

    def modify_accumulator(self,insn):
        dest=insn.operands[0]
        if dest.kind!="reg" or dest.reg not in self.acc:
            raise UnsupportedInstruction("invalid modification target")
        if not self.condition(insn.condition): return
        op=insn.mnemonic
        a=self.accumulator(dest.reg)
        if op in ("shr","shr4","shl","shl4"):
            count={"shr":-1,"shr4":-4,"shl":1,"shl4":4}[op]
            value,self.st0=alu.shift(self.st0,a,count,bool(self.st2&0x80))
        elif op in ("ror","rol"):
            value,self.st0=alu.rotate(self.st0,a,op=="rol")
        elif op in ("clr","clrr","not"):
            value=0 if op=="clr" else 0x8000 if op=="clrr" else ~a
            value &= alu.MASK36
            self.st0=alu.update_flags(self.st0,value)
        elif op in ("inc","dec","neg","rnd","pacr"):
            if op=="neg":
                value,self.st0=alu.addsub(self.st0,0,a,True)
            else:
                left=self.product_value() if op=="pacr" else a
                value,self.st0=alu.addsub(self.st0,left,0x8000 if op in ("rnd","pacr") else 1,op=="dec")
        else:
            raise UnsupportedInstruction("unsupported accumulator modification")
        self.put_acc(dest.reg,value)

    def raw_word(self,operand):
        # BMU operations read the architectural 16-bit slice, not the
        # saturated MOV/PUSH data-bus representation.
        name=operand.reg if operand.kind=="reg" else None
        if name and name[:2] in self.acc and name[-1] in "LH":
            return (self.accumulator(name[:2])>>(16 if name.endswith("H") else 0))&MASK
        return self.read_operand(operand)&MASK

    def shift_instruction(self,insn):
        op=insn.operands
        m=insn.mnemonic
        logical=bool(self.st2&0x80)
        if m in ("shfc","shfi"):
            if m=="shfc" and not self.condition(insn.condition): return
            # AT75C SHFC logical-V table is inconsistent with the general
            # logical shifter description; keep this variant explicit.
            if m=="shfc" and logical:
                raise UnsupportedInstruction("logical SHFC overflow flag not established")
            value=self.accumulator(op[0].reg)
        else:
            value=alu.signed(self.read_operand(op[0]),16)
        count=alu.signed(self.reg("SV"),16) if m in ("shfc","movs") else op[2].value
        try:
            result,flags=alu.shift(self.st0,value,count,logical)
        except ValueError as e:
            raise UnsupportedInstruction(str(e)) from e
        self.st0=flags
        self.put_acc(op[1].reg,result)

    def exponent_instruction(self,insn):
        src,dst=insn.operands
        if src.kind=="reg" and src.reg in self.acc:
            if src.reg==dst.reg:
                raise UnsupportedInstruction("EXP same source/destination accumulator")
            value=self.accumulator(src.reg)
        else:
            value=alu.signed(self.raw_word(src),16)<<16
        exponent=alu.exponent(value)
        self.write_reg("SV",exponent)
        if dst.reg!="SV": self.put_acc(dst.reg,exponent)

    def normalize(self,insn):
        a,pointer=insn.operands
        if self.st0&N: return
        if pointer.kind!="indirect" or pointer.mode not in (0,1,2,3):
            raise UnsupportedInstruction("unsupported NORM pointer")
        updated=self.modified_pointer(pointer.reg,pointer.mode)
        result,flags=alu.shift(self.st0,self.accumulator(a.reg),1)
        if pointer.mode:
            self._post[pointer.reg]=updated
            flags=(flags&~R)|(R if updated==0 else 0)
        self.st0=flags
        self.put_acc(a.reg,result)

    def test_bits(self,insn):
        first,second=insn.operands
        m=insn.mnemonic
        if m=="tstb":
            mask=1<<first.value
            value=self.raw_word(second)
        elif insn.form.startswith("alm_"):
            if first.kind=="reg" and first.reg==second.reg+"L":
                raise UnsupportedInstruction("bit test against own mask register")
            mask=self.accumulator(second.reg)&MASK
            value=self.raw_word(first)
        else:
            mask=first.value&MASK
            value=self.raw_word(second)
        passed=(value&mask)==(0 if m=="tst0" else mask)
        self.st0=(self.st0&~Z)|(Z if passed else 0)

    def multiply(self,insn):
        op=insn.mnemonic
        operands=insn.operands
        acc_dest=None
        if op not in ("mpy","mpysu","mpyi"):
            if operands[-1].kind!="reg" or operands[-1].reg not in ("A0","A1"):
                raise UnsupportedInstruction("invalid multiply-accumulate destination")
            acc_dest=operands[-1].reg
            operands=operands[:-1]
        if len(operands)==1 and insn.form=="alm_msu":
            y=self.reg("Y")
            x=self.read_operand(operands[0])
        elif len(operands)==2:
            y_op,x_op=operands
            # The documented y,REG/memory/immediate forms and dual-read
            # (rJ),(rI) forms with no post-modification. No invented pins.
            if y_op.kind=="reg" and y_op.reg=="Y":
                y=self.reg("Y")
                x=self.read_operand(x_op)
            elif y_op.kind=="indirect" and x_op.kind=="imm":
                y=self.read_operand(y_op)
                x=x_op.value&MASK
            elif y_op.kind=="indirect" and x_op.kind=="indirect" and y_op.reg in ("R4","R5") and x_op.reg in ("R0","R1","R2","R3"):
                y=self.read_operand(y_op)
                x=self.read_operand(x_op)
            else:
                raise UnsupportedInstruction("unsupported multiply source form")
        else:
            raise UnsupportedInstruction("unsupported multiply operands")
        y,x=y&MASK,x&MASK
        if acc_dest:
            previous=self.product_value(op in ("maa","maasu"))
            value,self.st0=alu.addsub(self.st0,self.accumulator(acc_dest),previous,op=="msu")
            self.put_acc(acc_dest,value)
        # Multiply updates the product after the old product was consumed.
        ys=y if op in ("macus","macuu") else alu.signed(y,16)
        xs=x if op in ("mpysu","macsu","macuu","maasu") else alu.signed(x,16)
        self.regs["Y"],self.regs["X"]=y,x
        self.product=(ys*xs)&0xffffffff

    def program_address(self,operand):
        if operand.kind=="indirect" and operand.mode==4 and operand.reg in ("A0","A1"):
            return self.accumulator(operand.reg)&MASK
        return self.address(operand)

    def move_program(self,insn):
        source,dest=insn.operands
        if insn.mnemonic=="movp":
            value=self.program.read(self.program_address(source))
            if dest.kind=="reg" and dest.reg in self.acc:
                wide=alu.signed(value,16)&alu.MASK36
                self.st0=alu.update_flags(self.st0,wide)
                self.put_acc(dest.reg,wide)
            else:
                self.write_operand(dest,value)
        else:
            value=self.read_operand(source)
            address=self.program_address(dest)
            if address in (self.pc,(self.pc+1)&MASK):
                raise UnsupportedInstruction("self-overlapping program move")
            self.program.write(address,value)

    def switch_context(self,restore=False,owner=None):
        owner=len(self.irq_frames) if owner is None else owner
        # One hardware shadow level. Keep the IE bit independent of shadow state.
        if restore:
            if self.context_shadow is None or self.context_owner!=owner:
                raise UnsupportedInstruction("no saved Oak context for this execution level")
            sv0,sv1,sv2=self.context_shadow
        else:
            if self.context_shadow is not None:
                raise UnsupportedInstruction("nested shadow context exceeds one level")
            self.context_shadow=(self.st0&0x0ffd,self.st1&0x0c00,self.st2&0xff)
            self.context_owner=owner
        page=self.st1&0xff
        self.st1=(self.st1&~0xff)|self.shadow_page
        self.shadow_page=page
        a,b=self.accumulator("A1"),self.accumulator("B1")
        self.put_acc("A1",b)
        self.put_acc("B1",a)
        if restore:
            self.st0=(self.st0&~0x0ffd)|sv0
            self.st1=(self.st1&~0x0c00)|sv1
            self.st2=(self.st2&~0xff)|sv2
            self.context_shadow=None
            self.context_owner=None
        else:
            self.st0=alu.update_flags(self.st0,b)

    def set_irq(self,line,level):
        """Set an external maskable input level; no PMB7850 wiring is presumed."""
        if line not in (0,1,2): raise ValueError("invalid IRQ line")
        bit=1<<(14,15,13)[line]
        if level: self.st2|=bit
        else: self.st2&=~bit

    def accept_interrupt(self,interruptible=True):
        """Accept at an explicitly provided instruction boundary.
        Other pipeline exceptions are not yet modeled. Caller controls
        IRQ signal levels and supplies interruptible=False at unsafe boundaries.
        Atmel vectors are core-reference values, not PMB7850 wiring.
        """
        owner=len(self.irq_frames)
        if not interruptible or self.delayed_pc is not None or not self.st0&IE or not self.loops.irq_allowed(owner): return None
        for line,vector in enumerate((0x0006,0x000e,0x0016)):
            pending=bool(self.st2&(1<<(14,15,13)[line]))
            mask=bool((self.st0&(1<<(2+line))) if line<2 else (self.st2&(1<<6)))
            if pending and mask:
                context=bool(self.icr_active&(1<<(line+1)))
                if context and self.context_shadow is not None:
                    raise UnsupportedInstruction("nested interrupt shadow context")
                self.push(self.pc)
                if context: self.switch_context(owner=owner+1)
                self.irq_frames.append((self.reg("SP"),line,context))
                self.st0&=~IE
                self.pc=vector
                self.cycles+=1
                return line
        return None

    def push(self,value):
        sp=(self.reg("SP")-1)&MASK
        self.data.write(sp,value)
        self.regs["SP"]=sp

    def peek_stack(self):
        return self.data.read(self.reg("SP"))

    def step(self):
        self._post={}
        self._icr_written=False
        prior_icr=self.icr_pending
        owner=len(self.irq_frames)
        hold_before=owner in self.loops.hold
        first=self.program.read(self.pc)
        try:
            insn=decode(first,pc=self.pc)
        except TruncatedInstruction:
            insn=decode(first,self.program.read((self.pc+1)&MASK),self.pc)
        m=insn.mnemonic
        prior_pc=self.delayed_pc
        if prior_pc is not None and m!="nop":
            raise UnsupportedInstruction("non-NOP in MOV PC delay slots")
        op=insn.operands
        next_pc=(self.pc+insn.words)&MASK
        ticks=insn.nominal_cycles
        # Preserve pipeline restrictions for the implemented loop forms.
        block=self.loops.blocks[-1] if self.loops.blocks and self.loops.blocks[-1].owner==owner else None
        if block and block.last-1<=self.pc<=block.last and (
            m in ("br","brr","call","callr","calla","ret","reti","rets","retd","retid","bkrep","rep")
            or any(o.reg in ("PC","LC") for o in op)):
            raise UnsupportedInstruction("prohibited instruction at block-repeat end")
        if block and block.last-1<=self.pc<=block.last and m=="break":
            raise UnsupportedInstruction("BREAK at block-repeat end")
        if m=="nop":
            pass
        elif m=="rep":
            count=self.raw_word(op[0])
            try:
                repeated=decode(self.program.read(next_pc),pc=next_pc)
            except TruncatedInstruction as e:
                raise UnsupportedInstruction("REP requires a one-word instruction") from e
            if repeated.mnemonic in ("br","brr","call","callr","calla","ret","reti","rets","retd","retid","trap","rep","bkrep","break") or any(o.reg in ("PC","REPC") for o in repeated.operands):
                raise UnsupportedInstruction("invalid repeated pipeline instruction")
            try: self.loops.start_repeat(owner,next_pc,count)
            except ValueError as e: raise UnsupportedInstruction(str(e)) from e
        elif m=="bkrep":
            count=self.raw_word(op[0])
            if block and op[0].reg=="LC":
                raise UnsupportedInstruction("LC cannot initialize nested block repeat")
            try: self.loops.start_block(owner,next_pc,op[1].value,count)
            except ValueError as e: raise UnsupportedInstruction(str(e)) from e
        elif m=="break":
            try: self.loops.break_block(owner,self.pc)
            except ValueError as e: raise UnsupportedInstruction(str(e)) from e
        elif m=="cntx":
            self.switch_context(bool(op[0].value))
        elif m=="eint":
            self.st0 |= IE
        elif m=="dint":
            self.st0 &= ~IE
        elif m=="lpg":
            self.st1=(self.st1 & 0xff00)|(op[0].value & 0xff)
        elif m=="load" and len(op)==2 and op[1].reg=="PS":
            self.st1=(self.st1 & ~(3<<10))|((op[0].value & 3)<<10)
        elif m=="load" and len(op)==2 and op[1].reg in ("MODI","MODJ","STEPI","STEPJ"):
            name=op[1].reg
            cfg="CFGI" if name.endswith("I") else "CFGJ"
            old=self.reg(cfg)
            self.write_reg(cfg,((old&0x7f)|((op[0].value&0x1ff)<<7)) if name.startswith("MOD") else ((old&0xff80)|(op[0].value&0x7f)))
        elif m=="modr" and len(op)==2 and op[0].kind=="indirect":
            name=op[0].reg
            value=self.modified_pointer(name,op[0].mode,bool(op[1].value))
            self.write_reg(name,value)
            self.st0=(self.st0&~R)|(R if value==0 else 0)
        elif m=="banke":
            for bit,name in enumerate(("CFGI","R4","R1","R0")):
                if op[0].value&(1<<bit):
                    self.regs[name],self.alternate[name]=self.alternate[name],self.regs[name]
        elif m in ("movp","movd") and len(op)==2:
            self.move_program(insn)
        elif m=="mov" and insn.form=="mov" and len(op)==2:
            if op[1].kind=="reg" and op[1].reg=="PC":
                # AT75C requires two NOPs after a write to PC. Execute both
                # delay slots before transferring to the selected address.
                if any(self.program.read((next_pc+k)&MASK)!=0 for k in (0,1)):
                    raise UnsupportedInstruction("MOV PC without documented NOPs")
                self.delayed_pc=(self.raw_word(op[0]),2)
            else:
                self.move(insn)
        elif m in ("add","addh","addl","sub","subh","subl","cmp","cmpu","or","xor","and") and len(op)==2:
            self.arithmetic(insn)
        elif m in ("clr","clrr","not","inc","dec","neg","rnd","pacr","shr","shr4","shl","shl4","rol","ror") and len(op)==1:
            self.modify_accumulator(insn)
        elif m in ("shfc","shfi","movs","movsi"):
            self.shift_instruction(insn)
        elif m=="exp":
            self.exponent_instruction(insn)
        elif m=="norm":
            self.normalize(insn)
        elif m in ("tst0","tst1","tstb"):
            self.test_bits(insn)
        elif m=="calla":
            target=self.accumulator(op[0].reg)&MASK
            self.push(next_pc)
            next_pc=target
        elif m=="lim" and len(op) in (1,2) and all(o.kind=="reg" and o.reg in ("A0","A1") for o in op):
            source=self.accumulator(op[0].reg)
            result=alu.limit32(source)
            self.st0=alu.update_flags(self.st0,result)
            if source!=result: self.st0|=L
            self.put_acc(op[-1].reg,result)
        elif m in ("mpy","mpyi","mpysu","mac","macsu","macus","macuu","maa","maasu","msu"):
            self.multiply(insn)
        elif m=="push":
            val,limited=self.bus_word(op[0])
            self.push(val)
            if limited: self.st0|=L
        elif m=="pop":
            dst=op[0]
            if dst.kind!="reg" or dst.reg not in GPR|STATUS or dst.reg=="SP":
                raise UnsupportedInstruction("unsupported POP destination")
            val=self.peek_stack()
            self.write_reg(dst.reg,val)
            self.regs["SP"]=(self.reg("SP")+1)&MASK
        elif m in ("br","brr","call","callr"):
            if len(op)!=1 or op[0].kind!="program":
                raise UnsupportedInstruction("unsupported branch operand")
            take=self.condition(insn.condition)
            if take:
                if m in ("call","callr"): self.push(next_pc)
                next_pc=op[0].value
            ticks=2+int(take) if m in ("br","call") else 2
        elif m in ("ret","rets","reti"):
            take=m=="rets" or self.condition(insn.condition)
            if take:
                sp=self.reg("SP")
                irq_return=bool(self.irq_frames and self.irq_frames[-1][0]==sp)
                if m=="reti" and not irq_return:
                    raise UnsupportedInstruction("RETI without a recognized maskable interrupt frame")
                if irq_return and (owner in self.loops.repeat or any(b.owner==owner for b in self.loops.blocks)):
                    raise UnsupportedInstruction("return with unfinished interrupt-owned loop")
                if m=="reti" and insn.context and (self.context_shadow is None or self.context_owner!=owner):
                    raise UnsupportedInstruction("RETI context without saved shadow")
                if irq_return and self.context_owner==owner and not (m=="reti" and insn.context):
                    raise UnsupportedInstruction("interrupt return without restoring saved shadow")
                next_pc=self.peek_stack()
                if m=="reti" and insn.context:
                    self.switch_context(True)
                extra=op[0].value if m=="rets" else 0
                self.regs["SP"]=(sp+1+extra)&MASK
                if irq_return:
                    self.irq_frames.pop()
                    if m=="reti": self.st0|=IE
            ticks=3 if take else 2
        else:
            raise UnsupportedInstruction(f"{m} execution not implemented")
        for reg,value in self._post.items(): self.regs[reg]=value
        self._post={}
        if prior_pc is not None:
            target,remaining=prior_pc
            self.delayed_pc=(target,remaining-1) if remaining>1 else None
            if remaining==1: next_pc=target
        self.pc=self.loops.finish(owner,self.pc,(self.pc+insn.words-1)&MASK,next_pc,hold_before)&MASK
        if prior_icr is not None:
            self.icr_active=prior_icr
            if not self._icr_written: self.icr_pending=None
        self.cycles+=ticks
        return insn
