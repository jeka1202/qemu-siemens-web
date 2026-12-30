# SPDX-License-Identifier: MIT
"""OakDSPCore 36-bit arithmetic, flags and 16-bit saturated bus output.
Reference: LSI CWDSP1660 Programmer's manual §3 (status flags);
Atmel AT75C DSP Subsystem pp.7–13, 23–24, instruction details.
No PMB7850-specific state or firmware is assumed.
"""
MASK36=(1<<36)-1
SIGN36=1<<35
Z,M,N,V,C,E,L,R,IE=(1<<k for k in (11,10,9,8,7,6,5,4,1))
SAT=1

def signed(v,width=36):
    v &= (1<<width)-1
    return v-(1<<width) if v&(1<<(width-1)) else v

def result_flags(value):
    """Z/M/N/E derived from actual 36-bit ALU output, not host integer sign."""
    value &= MASK36
    high=(value>>31)&31
    extension=high not in (0,31)
    normalized=value==0 or (bool((value>>31 ^ value>>30)&1) and not extension)
    return ((Z if value==0 else 0)|(M if value&SIGN36 else 0)|
            (N if normalized else 0)|(E if extension else 0))

def update_flags(st0,value,mask=Z|M|N|E):
    return (st0 & ~mask)|(result_flags(value)&mask)

def addsub(st0,a,b,subtract=False):
    """36-bit arithmetic and carry/borrow, signed overflow and sticky limit."""
    a,b=a&MASK36,b&MASK36
    exact=signed(a)-signed(b) if subtract else signed(a)+signed(b)
    value=(a-b if subtract else a+b)&MASK36
    overflow=not -SIGN36<=exact<SIGN36
    carry=a<b if subtract else a+b>MASK36
    st0=update_flags(st0,value)&~(V|C)
    if overflow: st0|=V|L
    if carry: st0|=C
    return value,st0

def limit32(value):
    val=signed(value)
    return max(-(1<<31),min((1<<31)-1,val))&MASK36

def accumulator_bus(value,high,saturation_disabled):
    """Return (16-bit bus value, whether the transfer was limited)."""
    value &= MASK36
    effective=value if saturation_disabled else limit32(value)
    return (effective>>(16 if high else 0))&0xffff,effective!=value

def shifted_product(product,ps,aligned=False):
    value=signed(product,32)
    if ps==1: value>>=1
    elif ps==2: value<<=1
    elif ps==3: value<<=2
    if aligned: value>>=16
    return value&MASK36
