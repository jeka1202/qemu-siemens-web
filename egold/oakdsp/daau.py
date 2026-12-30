# SPDX-License-Identifier: MIT
"""Oak data-address modification, based on LSI CWDSP1660 §2 (pp.49–50)
and CWDSP1640 examples 1–4 (pp.31–32), Atmel AT75C pp.14–17.
"""
def signed7(value):
    value &= 0x7f
    return value-128 if value&64 else value

def modify(address, mode, config, modulo=False):
    """Return the post-modified 16-bit address. Undefined configurations fault."""
    address &= 0xffff
    if mode not in (0,1,2,3):
        raise ValueError("invalid pointer modifier")
    delta=(0,1,-1,signed7(config))[mode]
    if not delta:
        return address
    if not modulo:
        return (address+delta)&0xffff
    limit=(config>>7)&0x1ff
    if limit==0:
        return address
    span=limit+abs(delta)
    if span&(span-1)==0: # full power-of-two wrap
        bits=(span-1).bit_length()
    else:
        if span%abs(delta):
            raise ValueError("undefined non-power-of-two modulo step")
        bits=limit.bit_length()
    mask=(1<<bits)-1
    low=address&mask
    if span&(span-1) and (low>limit or low%abs(delta)):
        raise ValueError("undefined initial circular pointer")
    if delta>0 and low==limit:
        low=0
    elif delta<0 and low==0:
        low=limit
    else:
        low=(low+delta)&mask
    return ((address&~mask)|low)&0xffff
