# SPDX-License-Identifier: MIT
"""OakDSPCore 36-bit arithmetic, flags and 16-bit saturated bus output.
Reference: LSI CWDSP1670 Programmer's manual §3 (status flags);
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

def shift(st0,value,count,logical=False):
    """Documented signed count in [-36,36]; C is last shifted-out bit.
    Arithmetic shift clears V on right/zero and detects 36-bit left overflow.
    Logical shifts preserve V/L as specified for MODA/B and MOVS.
    """
    if not -36<=count<=36: raise ValueError("invalid shift count")
    value &= MASK36
    carry=False
    overflow=False
    if count>0:
        carry=bool(value&(1<<(36-count)))
        exact=signed(value)<<count
        overflow=not -SIGN36<=exact<SIGN36
        result=(value<<count)&MASK36
    elif count<0:
        n=-count
        carry=bool(value&(1<<(n-1)))
        result=((value if logical else signed(value))>>n)&MASK36
    else:
        result=value
    st0=update_flags(st0,result)&~C
    if carry: st0|=C
    if not logical:
        st0 &= ~V
        if overflow: st0|=V|L
    return result,st0

def rotate(st0,value,left):
    value &= MASK36
    cin=bool(st0&C)
    if left:
        carry=bool(value&SIGN36)
        result=((value<<1)|int(cin))&MASK36
    else:
        carry=bool(value&1)
        result=(value>>1)|(SIGN36 if cin else 0)
    st0=update_flags(st0,result)&~C
    if carry: st0|=C
    return result,st0

def exponent(value):
    """Number of leading sign bits minus 5 (AT75C normalization table)."""
    value &= MASK36
    uniform=(~value)&MASK36 if value&SIGN36 else value
    return 36-uniform.bit_length()-5

def word_flags(st0,value):
    """Z and M for 16-bit ALB operations; other status bits unchanged."""
    value &= 0xffff
    return (st0&~(Z|M))|(Z if value==0 else 0)|(M if value&0x8000 else 0)
