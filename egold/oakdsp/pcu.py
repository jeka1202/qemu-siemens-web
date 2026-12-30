# SPDX-License-Identifier: MIT
"""Functional Oak hardware loops (Atmel AT75C pp.18,43–44,101).
Counts encode remaining repetitions minus one. No guessed pipeline timing.
"""
from dataclasses import dataclass,field

@dataclass
class Repeat:
    address: int
    count: int
    started: bool=False

@dataclass
class Block:
    start: int
    last: int
    count: int
    owner: int

@dataclass
class Loops:
    repeat: dict[int,Repeat]=field(default_factory=dict)
    blocks: list[Block]=field(default_factory=list)
    hold: set[int]=field(default_factory=set)
    last_lc: int=0

    def lc(self):
        return self.blocks[-1].count if self.blocks else self.last_lc

    def write_lc(self,value):
        value&=0xffff
        if self.blocks: self.blocks[-1].count=value
        else: self.last_lc=value

    def repc(self):
        return self.repeat[max(self.repeat)].count if self.repeat else 0

    def icr_loop_bits(self):
        return (len(self.blocks)<<5)|(0x10 if self.blocks else 0)

    def clear_blocks(self):
        self.last_lc=self.lc()
        self.blocks.clear()

    def start_repeat(self,owner,address,count):
        if owner in self.repeat or len(self.repeat)>=2:
            raise ValueError("unsupported nested repeat")
        self.repeat[owner]=Repeat(address,count&0xffff)

    def start_block(self,owner,start,last,count):
        if len(self.blocks)>=4 or last<=start:
            raise ValueError("invalid block-repeat range/depth")
        if any(b.last==last for b in self.blocks):
            raise ValueError("nested blocks share final address")
        if self.blocks and self.blocks[-1].owner==owner:
            parent=self.blocks[-1]
            if not parent.start<=start<=last<parent.last:
                raise ValueError("invalid nested block range")
        self.blocks.append(Block(start,last,count&0xffff,owner))

    def break_block(self,owner,pc):
        if not self.blocks or self.blocks[-1].owner!=owner or pc==self.blocks[-1].last:
            raise ValueError("invalid BREAK")
        gone=self.blocks.pop()
        if not self.blocks: self.last_lc=gone.count

    def irq_allowed(self,owner):
        rep=self.repeat.get(owner)
        if owner in self.hold or (rep and not rep.started):
            return False
        if rep and len(self.repeat)>1:
            return False
        return True

    def finish(self,owner,pc,end_word,next_pc,hold_before):
        """Apply zero-overhead loop control after a successful instruction."""
        if hold_before:
            self.hold.discard(owner)
        rep=self.repeat.get(owner)
        if rep and rep.address==pc:
            rep.started=True
            if rep.count:
                rep.count-=1
                return pc
            del self.repeat[owner]
            self.hold.add(owner)
        if self.blocks and self.blocks[-1].owner==owner:
            b=self.blocks[-1]
            if b.last==end_word:
                if b.count:
                    b.count-=1
                    return b.start
                self.blocks.pop()
                if not self.blocks: self.last_lc=0
        return next_pc
