# SPDX-License-Identifier: MIT
"""Run the original publicly released Mask ROM 1203 in the Oak reference.

Physical C60 measurements: siemens-mobile-hacks/hwdb a928063a5 and
egold-dev f9381964. This is a DSP-only boot prerequisite, not C55 fullflash.
Only measured ordinary register semantics needed by the boot loop are modeled.
No mask ROM is embedded, patched, or recreated. Input hashes are verified.
"""
from pathlib import Path
import argparse,hashlib,struct
from core import Core,WordMemory,ExecutionFault,UnsupportedInstruction

PROGRAM_SHA="736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff"
DATA_SHA="f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1"

def read_words(path,count,digest):
    data=Path(path).read_bytes()
    if len(data)!=count*2 or hashlib.sha256(data).hexdigest()!=digest:
        raise ValueError("upstream Mask ROM hash or size mismatch")
    return struct.unpack("<"+"H"*count,data)

class BootData:
    def __init__(self,rom):
        self.rom=rom
        self.x=[0]*0x3c00
        self.y=[0]*0x800
        self.shared=[0]*0x200
        self.flags=0
        self.interrupt0=0
        self.debug=0
        self.version_writes=[]
    def read(self,a):
        if 0<=a<0x3c00:return self.x[a]
        if 0x4000<=a<0xd000:return self.rom[a-0x4000]
        if 0xe000<=a<0xe200:return self.shared[a-0xe000]
        if 0xf800<=a<=0xffff:return self.y[a-0xf800]
        if a==0xe501:return self.interrupt0
        if a==0xe599:return self.flags
        if a==0xe59f:return self.debug
        if a==0xe5a1:return 0xa030 # independently measured hardware ID
        raise ExecutionFault(f"unmapped DSP data read {a:04x}")
    def write(self,a,v):
        v&=0xffff
        if 0<=a<0x3c00:self.x[a]=v
        elif 0xe000<=a<0xe200:
            self.shared[a-0xe000]=v
            if a in (0xe000,0xe001):self.version_writes.append(a)
        elif 0xf800<=a<=0xffff:self.y[a-0xf800]=v
        elif a==0xe59a:self.flags|=v
        elif a==0xe59b:self.flags&=~v
        elif a==0xe503:self.interrupt0&=~v
        elif a==0xe59f:self.debug=v&1
        else:raise ExecutionFault(f"unmapped or readonly DSP data write {a:04x}")
    def submit(self,command,address,count,words=()):
        if self.flags&1:raise RuntimeError("previous DSP command not completed")
        self.shared[:3]=[command,address,count]
        if words:self.shared[3:3+len(words)]=words
        self.flags|=1
        self.interrupt0|=1

def run_until(cpu,data,predicate,max_steps=40000):
    for n in range(max_steps):
        if predicate():return n
        try:cpu.step()
        except (ExecutionFault,UnsupportedInstruction) as e:
            raise RuntimeError(f"original ROM stopped at {cpu.pc:04x}, {n} steps: {e}") from e
    raise RuntimeError("original ROM exceeded bounded instruction budget")

def main(program_path,data_path):
    p=read_words(program_path,0xf000,PROGRAM_SHA)
    d=read_words(data_path,0x9000,DATA_SHA)
    # Physically measured immutable branch vector to 0x1002; not a replacement ROM.
    # See egold-dev unit/dsp/memory.c (test_reset_vector).
    pm={a:0 for a in range(0x1000)}
    pm[0],pm[1]=0x4180,0x1002
    pm.update({0x1000+i:v for i,v in enumerate(p)})
    mem=BootData(d)
    cpu=Core(WordMemory(pm,True,set(range(2,0x1000))),mem)
    steps=run_until(cpu,mem,lambda:cpu.pc==0x104c and mem.version_writes.count(0xe000)>0
                    and mem.version_writes.count(0xe001)>0 and not mem.flags&1)
    assert mem.shared[0]==0x1203 and mem.shared[1]==0xa030,"original code did not return measured startup versions"
    assert mem.version_writes==[0xe000,0xe001]
    print(f"Original Mask ROM booted into host wait loop: {steps} executed instructions, {cpu.cycles} nominal cycles; startup word and hardware ID written by DSP program.")
    # Actual ROM program reads from its real loaded ROM into shared RAM.
    mem.submit(3,0x1000,3)
    count=run_until(cpu,mem,lambda:not mem.flags&1 and cpu.pc==0x104c)
    assert mem.shared[3:6]==list(p[:3]),"ROM-driven PREAD mismatch"
    print(f"Original ROM PREAD executed in {count} instructions; 3 words matched, no bytes exported.")
    mem.submit(4,0x4000,3)
    count=run_until(cpu,mem,lambda:not mem.flags&1 and cpu.pc==0x104c)
    assert mem.shared[3:6]==list(d[:3]),"ROM-driven DREAD mismatch"
    print(f"Original ROM DREAD executed in {count} instructions; 3 words matched, no bytes exported.")
    assert cpu.program.words[0x1000]==p[0]
    print("Original program and data ROM inputs unchanged; no C55 compatibility claim.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("program");p.add_argument("data")
    a=p.parse_args();main(a.program,a.data)
