# SPDX-License-Identifier: MIT
"""Explicit shared-memory bridge for the independent Oak execution engine.

The A55/C55 service diagram documents a 512x16 dual-port shared block.
It does not establish its DSP-side address, host MMIO assignment, byte-lane
semantics, or interrupt wiring. These are not inferred here. This module
exposes only configured word transfers to a single backing store, not a
C55 command handler or fake firmware/ROM.
"""
from dataclasses import dataclass, field
try:
    from .core import ExecutionFault, WordMemory
except ImportError:
    from core import ExecutionFault, WordMemory

SHARED_WORDS = 512

@dataclass
class SharedWords:
    words: list[int]
    def __post_init__(self):
        if len(self.words)!=SHARED_WORDS or any(not 0<=word<=0xffff for word in self.words):
            raise ValueError("supply exactly 512 initial 16-bit words")
        self.words=list(self.words)

    def read(self,offset):
        if not 0<=offset<SHARED_WORDS:
            raise ExecutionFault("shared word offset out of range")
        return self.words[offset]

    def write(self,offset,value):
        if not 0<=offset<SHARED_WORDS:
            raise ExecutionFault("shared word offset out of range")
        self.words[offset]=value&0xffff

@dataclass
class DSPDataBus:
    local: WordMemory
    shared: SharedWords
    dsp_base: int
    def __post_init__(self):
        if not 0<=self.dsp_base<=0x10000-SHARED_WORDS:
            raise ValueError("shared window must fit inside DSP data address space")
        if any(self.dsp_base<=a<self.dsp_base+SHARED_WORDS for a in self.local.words):
            raise ValueError("shared window overlaps explicitly mapped local memory")

    def read(self,address):
        address&=0xffff
        if self.dsp_base<=address<self.dsp_base+SHARED_WORDS:
            return self.shared.read(address-self.dsp_base)
        return self.local.read(address)

    def write(self,address,value):
        address&=0xffff
        if self.dsp_base<=address<self.dsp_base+SHARED_WORDS:
            self.shared.write(address-self.dsp_base,value)
        else:
            self.local.write(address,value)

@dataclass
class HostWordPort:
    """Abstract host-side word offsets; no physical addresses or IRQ numbers."""
    shared: SharedWords
    def read(self,offset):
        return self.shared.read(offset)
    def write(self,offset,value):
        self.shared.write(offset,value)
