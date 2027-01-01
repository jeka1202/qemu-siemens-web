/* SPDX-License-Identifier: MIT
 * Independent native Oak functional engine. Semantics correspond to the
 * documented reference subset in core.py/alu.py/daau.py; not an OAK78 SoC.
 */
#include "oak_native.h"
#include <string.h>

#define MASK36 UINT64_C(0xfffffffff)
#define SIGN36 UINT64_C(0x800000000)
enum { Z=1<<11,M=1<<10,N=1<<9,V=1<<8,C=1<<7,E=1<<6,L=1<<5,R=1<<4,IE=1<<1,SAT=1 };

static int64_t sign36(uint64_t v) {
    v&=MASK36;
    return (v&SIGN36)?(int64_t)v-(INT64_C(1)<<36):(int64_t)v;
}
static int32_t sign16(uint16_t v) {return (v&0x8000)?(int32_t)v-65536:v;}
static int32_t sign8(uint16_t v) {v&=255;return (v&128)?(int32_t)v-256:v;}
static int32_t sign7(uint16_t v) {v&=127;return (v&64)?(int32_t)v-128:v;}
static int acc_index(unsigned r) {
    switch(r) {
    case OAK_REG_A0:return 0;case OAK_REG_A1:return 1;
    case OAK_REG_B0:return 2;case OAK_REG_B1:return 3;
    default:return -1;
    }
}
static int half_index(unsigned r,bool *high) {
    switch(r) {
    case OAK_REG_A0L:*high=false;return 0;case OAK_REG_A0H:*high=true;return 0;
    case OAK_REG_A1L:*high=false;return 1;case OAK_REG_A1H:*high=true;return 1;
    case OAK_REG_B0L:*high=false;return 2;case OAK_REG_B0H:*high=true;return 2;
    case OAK_REG_B1L:*high=false;return 3;case OAK_REG_B1H:*high=true;return 3;
    default:return -1;
    }
}
static bool ext_reg(unsigned r) {return r>=OAK_REG_EXT0&&r<=OAK_REG_EXT3;}
static bool plain_reg(unsigned r) {
    return (r>=OAK_REG_R0&&r<=OAK_REG_Y)||r==OAK_REG_SP||r==OAK_REG_CFGI||
           r==OAK_REG_CFGJ||r==OAK_REG_SV||r==OAK_REG_X||r==OAK_REG_MIXP;
}
static void put_acc(OakCPU *s,int a,uint64_t v) {
    v&=MASK36;s->acc[a]=v;
    if(a==0)s->st0=(s->st0&0xfff)|((v>>32)<<12);
    if(a==1)s->st1=(s->st1&0xfff)|((v>>32)<<12);
}
static bool reg_read(const OakCPU *s,unsigned r,uint16_t *out) {
    if(r==OAK_REG_ST0)*out=s->st0;
    else if(r==OAK_REG_ST1)*out=s->st1;
    else if(r==OAK_REG_ST2)*out=s->st2;
    else if(r==OAK_REG_ICR)*out=s->icr|s->icr_fixed|(s->block_depth?0x10:0);
    else if(r==OAK_REG_LC)*out=s->block_depth?(uint16_t)(s->blocks[s->block_depth-1].remaining-1):s->lc_latch;
    else if(r==OAK_REG_DVM)*out=s->dvm;
    else if(r==OAK_REG_REPC)*out=s->repeat_remaining?(uint16_t)(s->repeat_remaining-1):0;
    else if(ext_reg(r))return s->bus.ext_read&&s->bus.ext_read(s->bus.opaque,r-OAK_REG_EXT0,out);
    else if(plain_reg(r))*out=s->reg[r];
    else return false;
    return true;
}
static bool reg_write(OakCPU *s,unsigned r,uint16_t v) {
    if(r==OAK_REG_ST0){s->st0=v;s->acc[0]=(s->acc[0]&UINT64_C(0xffffffff))|((uint64_t)(v>>12)<<32);}
    else if(r==OAK_REG_ST1){s->st1=(v&0xfcff)|s->st1_fixed;s->acc[1]=(s->acc[1]&UINT64_C(0xffffffff))|((uint64_t)(v>>12)<<32);}
    else if(r==OAK_REG_ST2)s->st2=(s->st2&0xec00)|(v&0x03ff)|s->st2_fixed;
    else if(r==OAK_REG_ICR){s->icr=v&15;if(v&0x10)s->block_depth=0;}
    else if(r==OAK_REG_DVM)s->dvm=v;
    else if(r==OAK_REG_P){s->product=(s->product&0xffff)|((uint32_t)v<<16);s->product_unsigned=false;}
    else if(r==OAK_REG_LC){s->lc_latch=v;if(s->block_depth)s->blocks[s->block_depth-1].remaining=(uint32_t)v+1;}
    else if(ext_reg(r))return s->bus.ext_write&&s->bus.ext_write(s->bus.opaque,r-OAK_REG_EXT0,v);
    else if(plain_reg(r))s->reg[r]=v;
    else return false;
    return true;
}
static uint16_t result_flags(uint64_t v) {
    v&=MASK36;
    unsigned h=(unsigned)(v>>31);
    bool e=h!=0&&h!=31;
    bool n=v==0||(!e&&((v>>31^v>>30)&1));
    return (v==0?Z:0)|(v&SIGN36?M:0)|(n?N:0)|(e?E:0);
}
static void update_flags(OakCPU *s,uint64_t v,unsigned mask) {
    s->st0=(s->st0&~mask)|(result_flags(v)&mask);
}
static uint64_t addsub(OakCPU *s,uint64_t a,uint64_t b,bool sub) {
    a&=MASK36;b&=MASK36;
    int64_t exact=sign36(a)+(sub?-sign36(b):sign36(b));
    uint64_t v=(sub?a-b:a+b)&MASK36;
    update_flags(s,v,Z|M|N|E);s->st0&=~(V|C);
    if(exact<-(INT64_C(1)<<35)||exact>=(INT64_C(1)<<35))s->st0|=V|L;
    if(sub?a<b:a+b>MASK36)s->st0|=C;
    return v;
}
static uint64_t limit32(uint64_t v) {
    int64_t x=sign36(v);
    if(x>INT32_MAX)x=INT32_MAX;
    if(x<INT32_MIN)x=INT32_MIN;
    return (uint64_t)x&MASK36;
}
static uint64_t product_value(const OakCPU *s) {
    int64_t v=!s->product_unsigned&&(s->product&0x80000000u)?(int64_t)s->product-(INT64_C(1)<<32):s->product;
    switch((s->st1>>10)&3) {
    case 1:v=v>=0?v/2:-((-v+1)/2);break;
    case 2:v*=2;break;case 3:v*=4;break;
    }
    return (uint64_t)v&MASK36;
}
static bool condition(const OakCPU *s,unsigned cc) {
    bool z=s->st0&Z,m=s->st0&M;
    switch(cc) {
    case 0:return true;case 1:return z;case 2:return !z;case 3:return !m&&!z;
    case 4:return !m;case 5:return m;case 6:return m||z;case 7:return !(s->st0&N);
    case 8:return s->st0&C;case 9:return s->st0&V;case 10:return s->st0&E;
    case 11:return s->st0&L;case 12:return !(s->st0&R);case 13:return !(s->st2&(1<<10));
    case 14:return s->st2&(1<<10);case 15:return s->st2&(1<<11);default:return false;
    }
}
static bool pointer_next(OakCPU *s,unsigned reg,unsigned mode,bool no_mod,uint16_t *out) {
    if(reg<OAK_REG_R0||reg>OAK_REG_R5||mode>3)return false;
    unsigned i=reg-OAK_REG_R0;
    uint16_t cfg=s->reg[i>=4?OAK_REG_CFGJ:OAK_REG_CFGI],a=s->reg[reg];
    int delta=mode==0?0:mode==1?1:mode==2?-1:sign7(cfg);
    if(!delta){*out=a;return true;}
    if(no_mod||!(s->st2&(1u<<i))){*out=(uint16_t)(a+delta);return true;}
    unsigned limit=cfg>>7;
    if(!limit){*out=a;return true;}
    unsigned magnitude=delta<0?-delta:delta,span=limit+magnitude,bits=0,mask,low;
    bool power=(span&(span-1))==0;
    if(!power&&span%magnitude)return false;
    for(unsigned n=power?span-1:limit;n;n>>=1)bits++;
    mask=(1u<<bits)-1;low=a&mask;
    if(!power&&(low>limit||low%magnitude))return false;
    if(delta>0&&low==limit)low=0;
    else if(delta<0&&low==0)low=limit;
    else low=(low+delta)&mask;
    *out=(uint16_t)((a&~mask)|low);return true;
}
static OakResult address(OakCPU *s,const OakOperand *o,uint16_t *out) {
    switch(o->kind) {
    case OAK_KIND_DATA_PAGE:*out=((s->st1&255)<<8)|(o->value&255);return OAK_OK;
    case OAK_KIND_DATA_ABSOLUTE:*out=(uint16_t)o->value;return OAK_OK;
    case OAK_KIND_DATA_INDEX:*out=(uint16_t)(s->reg[OAK_REG_RB]+o->value);return OAK_OK;
    case OAK_KIND_INDIRECT:
        if(o->mode==0||o->mode==4)return reg_read(s,o->reg,out)?OAK_OK:OAK_UNSUPPORTED;
        if(!reg_read(s,o->reg,out))return OAK_UNSUPPORTED;
        if(!pointer_next(s,o->reg,o->mode,false,&s->reg[o->reg]))return OAK_UNSUPPORTED;
        return OAK_OK;
    default:return OAK_UNSUPPORTED;
    }
}
static OakResult read_op(OakCPU *s,const OakOperand *o,uint16_t *out) {
    uint16_t a;
    if(o->kind==OAK_KIND_IMM){*out=(uint16_t)o->value;return OAK_OK;}
    if(o->kind==OAK_KIND_REG)return reg_read(s,o->reg,out)?OAK_OK:OAK_UNSUPPORTED;
    OakResult x=address(s,o,&a);if(x!=OAK_OK)return x;
    return s->bus.data_read&&s->bus.data_read(s->bus.opaque,a,out)?OAK_OK:OAK_MEMORY_FAULT;
}
static OakResult write_op(OakCPU *s,const OakOperand *o,uint16_t v) {
    uint16_t a;
    if(o->kind==OAK_KIND_REG)return reg_write(s,o->reg,v)?OAK_OK:OAK_UNSUPPORTED;
    OakResult x=address(s,o,&a);if(x!=OAK_OK)return x;
    return s->bus.data_write&&s->bus.data_write(s->bus.opaque,a,v)?OAK_OK:OAK_MEMORY_FAULT;
}
static OakResult bus_word(OakCPU *s,const OakOperand *o,uint16_t *out,bool raw) {
    bool high=false;int a=o->kind==OAK_KIND_REG?half_index(o->reg,&high):-1;
    if(a<0)return read_op(s,o,out);
    uint64_t v=s->acc[a],l=(raw||(s->st0&SAT))?v:limit32(v);
    if(l!=v)s->st0|=L;
    *out=(uint16_t)(l>>(high?16:0));return OAK_OK;
}
static OakResult move(OakCPU *s,const OakInstruction *i) {
    const OakOperand *src=&i->args[0],*dst=&i->args[1];
    int a=src->kind==OAK_KIND_REG?acc_index(src->reg):-1;
    int d=dst->kind==OAK_KIND_REG?acc_index(dst->reg):-1;
    if(src->kind==OAK_KIND_REG&&dst->kind==OAK_KIND_REG&&src->reg==dst->reg)return OAK_UNSUPPORTED;
    if((src->kind==OAK_KIND_INDIRECT&&src->mode>=1&&src->mode<=3&&dst->kind==OAK_KIND_REG&&src->reg==dst->reg)||
       (dst->kind==OAK_KIND_INDIRECT&&dst->mode>=1&&dst->mode<=3&&src->kind==OAK_KIND_REG&&src->reg==dst->reg))
        return OAK_UNSUPPORTED;
    if(a>=0&&dst->kind==OAK_KIND_REG&&(dst->reg==OAK_REG_X||dst->reg==OAK_REG_DVM)){
        /* The dedicated AB encoding selects the accumulator low transfer
         * to X/DVM, not a full 36-bit register move. */
        uint64_t v=s->acc[a],l=(s->st0&SAT)?v:limit32(v);
        if(v!=l)s->st0|=L;
        return reg_write(s,dst->reg,(uint16_t)l)?OAK_OK:OAK_UNSUPPORTED;
    }
    if(a>=0||(src->kind==OAK_KIND_REG&&src->reg==OAK_REG_P)) {
        if(d<0||(a<0&&d>1))return OAK_UNSUPPORTED;
        uint64_t v=a<0?product_value(s):s->acc[a];
        update_flags(s,v,Z|M|N|E);put_acc(s,d,v);return OAK_OK;
    }
    uint16_t v;OakResult x=bus_word(s,src,&v,false);if(x!=OAK_OK)return x;
    bool high=false;int half=dst->kind==OAK_KIND_REG?half_index(dst->reg,&high):-1;
    if(src->kind==OAK_KIND_IMM&&i->words==1) {
        if(dst->kind==OAK_KIND_REG&&dst->reg==OAK_REG_ICR)v&=31;
        else if(dst->kind==OAK_KIND_REG&&(plain_reg(dst->reg)||ext_reg(dst->reg)||(half>=0&&high)))v=(uint16_t)sign8(v);
        else if(half<0)return OAK_UNSUPPORTED;
    }
    if(d>=0) {
        uint64_t wide=(uint64_t)sign16(v)&MASK36;
        update_flags(s,wide,Z|M|N|E);put_acc(s,d,wide);
    } else if(half>=0) {
        uint64_t wide=high?(uint64_t)((int64_t)sign16(v)*65536)&MASK36:v;
        update_flags(s,wide,Z|M|N|E);put_acc(s,half,wide);
    } else return write_op(s,dst,v);
    return OAK_OK;
}
static OakResult arithmetic(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=&i->args[0],*d=&i->args[1];
    int a=acc_index(d->reg);if(d->kind!=OAK_KIND_REG||a<0||a>1)return OAK_UNSUPPORTED;
    int bacc=o->kind==OAK_KIND_REG?acc_index(o->reg):-1;
    bool p=o->kind==OAK_KIND_REG&&o->reg==OAK_REG_P;
    bool wide=bacc>=0||p;
    if(bacc==a||bacc>1)return OAK_UNSUPPORTED;
    uint64_t av=s->acc[a],bv;unsigned op=i->op;
    if(wide) {
        if(op==OAK_ADDH||op==OAK_ADDL||op==OAK_SUBH||op==OAK_SUBL||op==OAK_CMPU)return OAK_UNSUPPORTED;
        bv=p?product_value(s):s->acc[bacc];
    } else {
        uint16_t t;OakResult x=bus_word(s,o,&t,false);if(x!=OAK_OK)return x;
        if(op==OAK_OR||op==OAK_XOR||op==OAK_AND||op==OAK_ADDL||op==OAK_SUBL||op==OAK_CMPU||
           (o->kind==OAK_KIND_IMM&&i->words==1))bv=t;
        else {int64_t v=sign16(t);if(op==OAK_ADDH||op==OAK_SUBH)v*=65536;bv=(uint64_t)v&MASK36;}
    }
    uint64_t v;
    if(op==OAK_AND) {
        v=av&bv;update_flags(s,v,Z|M|N|E);
        if(o->kind==OAK_KIND_IMM&&i->words==1)v=(v&255)|(av&0xff00);
    } else if(op==OAK_OR||op==OAK_XOR) {
        v=op==OAK_OR?av|bv:av^bv;update_flags(s,v,Z|M|N|E);
    } else v=addsub(s,av,bv,op==OAK_SUB||op==OAK_SUBH||op==OAK_SUBL||op==OAK_CMP||op==OAK_CMPU);
    if(op!=OAK_CMP&&op!=OAK_CMPU)put_acc(s,a,v);
    return OAK_OK;
}
static OakResult program_address(OakCPU *s,const OakOperand *o,uint16_t *out) {
    if(o->kind==OAK_KIND_INDIRECT&&o->mode==4) {
        int a=acc_index(o->reg);
        if(a>=0&&a<=1){*out=(uint16_t)s->acc[a];return OAK_OK;}
    }
    return address(s,o,out);
}
static OakResult move_program(OakCPU *s,const OakInstruction *i) {
    const OakOperand *src=&i->args[0],*dst=&i->args[1];
    uint16_t a,v;OakResult r;
    if(i->op==OAK_MOVP) {
        r=program_address(s,src,&a);if(r!=OAK_OK)return r;
        if(!s->bus.program_read||!s->bus.program_read(s->bus.opaque,a,&v))return OAK_MEMORY_FAULT;
        int d=dst->kind==OAK_KIND_REG?acc_index(dst->reg):-1;
        if(d>=0){uint64_t wide=(uint64_t)sign16(v)&MASK36;update_flags(s,wide,Z|M|N|E);put_acc(s,d,wide);return OAK_OK;}
        return write_op(s,dst,v);
    }
    r=read_op(s,src,&v);if(r!=OAK_OK)return r;
    r=program_address(s,dst,&a);if(r!=OAK_OK)return r;
    if(a==s->pc||a==(uint16_t)(s->pc+1))return OAK_UNSUPPORTED;
    return s->bus.program_write&&s->bus.program_write(s->bus.opaque,a,v)?OAK_OK:OAK_MEMORY_FAULT;
}
static OakResult test_bits(OakCPU *s,const OakInstruction *i) {
    const OakOperand *a=&i->args[0],*b=&i->args[1];
    uint16_t mask,v;OakResult r;
    if(i->op==OAK_TSTB) {mask=(uint16_t)(1u<<a->value);r=bus_word(s,b,&v,true);}
    else if(i->form==OAK_ALM_TST0||i->form==OAK_ALM_TST1) {
        int ac=acc_index(b->reg);if(ac<0||ac>1)return OAK_UNSUPPORTED;
        mask=(uint16_t)s->acc[ac];r=bus_word(s,a,&v,true);
    } else {mask=(uint16_t)a->value;r=bus_word(s,b,&v,true);}
    if(r!=OAK_OK)return r;
    s->st0=(s->st0&~Z)|((v&mask)==(i->op==OAK_TST0?0:mask)?Z:0);return OAK_OK;
}
static bool loop_control(unsigned op) {
    switch(op){case OAK_BR:case OAK_BRR:case OAK_CALL:case OAK_CALLR:
    case OAK_CALLA:case OAK_RET:case OAK_RETS:case OAK_RETI:case OAK_RETD:case OAK_RETID:
    case OAK_REP:case OAK_BKREP:case OAK_BREAK:case OAK_TRAP:return true;
    default:return false;}
}
static OakResult shifter(OakCPU *s,uint64_t v,int count,bool logical,uint64_t *out) {
    if(count< -36||count>36)return OAK_UNSUPPORTED;
    v&=MASK36;
    bool carry=false,overflow=false;
    uint64_t result=v;
    if(count>0) {
        carry=!!(v&(UINT64_C(1)<<(36-count)));
        int64_t sv=sign36(v);
        if(count==36)overflow=sv!=0;
        else {int64_t limit=INT64_C(1)<<(35-count);overflow=sv< -limit||sv>=limit;}
        result=(v<<count)&MASK36;
    } else if(count<0) {
        unsigned n=(unsigned)-count;
        carry=!!(v&(UINT64_C(1)<<(n-1)));
        result=v>>n;
        if(!logical&&(v&SIGN36))result|=MASK36^(MASK36>>n);
    }
    update_flags(s,result,Z|M|N|E);s->st0&=~C;
    if(carry)s->st0|=C;
    if(!logical){s->st0&=~V;if(overflow)s->st0|=V|L;}
    *out=result;return OAK_OK;
}
static uint64_t rotate(OakCPU *s,uint64_t v,bool left) {
    v&=MASK36;bool cin=!!(s->st0&C),carry;
    uint64_t out;
    if(left){carry=!!(v&SIGN36);out=((v<<1)|cin)&MASK36;}
    else{carry=!!(v&1);out=(v>>1)|(cin?SIGN36:0);}
    update_flags(s,out,Z|M|N|E);s->st0=(s->st0&~C)|(carry?C:0);return out;
}
static OakResult shift_instruction(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=i->args;
    int d=acc_index(o[1].reg);if(d<0)return OAK_UNSUPPORTED;
    bool logical=!!(s->st2&0x80);
    int count;uint64_t v,result;OakResult r;
    if(i->op==OAK_SHFC||i->op==OAK_SHFI) {
        if(i->op==OAK_SHFC&&!condition(s,i->cond))return OAK_OK;
        /* Physical logical SHFC cases use the documented logical shifter. */
        int a=acc_index(o[0].reg);if(a<0)return OAK_UNSUPPORTED;
        v=s->acc[a];
    } else {
        uint16_t word;r=bus_word(s,o,&word,i->op==OAK_MOVS);if(r!=OAK_OK)return r;
        v=(uint64_t)sign16(word)&MASK36;
    }
    count=i->op==OAK_SHFC||i->op==OAK_MOVS?sign16(s->reg[OAK_REG_SV]):o[2].value;
    r=shifter(s,v,count,logical,&result);if(r==OAK_OK)put_acc(s,d,result);
    return r;
}
static OakResult exponent_instruction(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=i->args;
    int a=o[0].kind==OAK_KIND_REG?acc_index(o[0].reg):-1;
    uint64_t v;
    if(a>=0) {
        if(o[0].reg==o[1].reg)return OAK_UNSUPPORTED;
        v=s->acc[a];
    } else {
        uint16_t w;OakResult r=bus_word(s,o,&w,true);if(r!=OAK_OK)return r;
        v=(uint64_t)((int64_t)sign16(w)*65536)&MASK36;
    }
    uint64_t uniform=(v&SIGN36)?(~v&MASK36):v;
    int bits=0;while(uniform){uniform>>=1;bits++;}
    int n=31-bits;
    s->reg[OAK_REG_SV]=(uint16_t)n;
    if(o[1].reg!=OAK_REG_SV){int d=acc_index(o[1].reg);if(d<0||d>1)return OAK_UNSUPPORTED;put_acc(s,d,(uint64_t)n);}
    return OAK_OK;
}
static OakResult normalize(OakCPU *s,const OakInstruction *i) {
    if(s->st0&N)return OAK_OK;
    int a=acc_index(i->args[0].reg);const OakOperand *p=&i->args[1];
    uint16_t updated;
    if(a<0||p->kind!=OAK_KIND_INDIRECT||!pointer_next(s,p->reg,p->mode,false,&updated))return OAK_UNSUPPORTED;
    uint64_t v;OakResult r=shifter(s,s->acc[a],1,false,&v);if(r!=OAK_OK)return r;
    if(p->mode){s->reg[p->reg]=updated;s->st0=(s->st0&~R)|(updated==0?R:0);}
    put_acc(s,a,v);return OAK_OK;
}
static OakResult word_alu(OakCPU *s,const OakInstruction *i) {
    const OakOperand *dst=&i->args[1];
    uint16_t val,a=0,imm=(uint16_t)i->args[0].value;
    bool high=false;int half=dst->kind==OAK_KIND_REG?half_index(dst->reg,&high):-1;
    OakResult r;
    if(dst->kind==OAK_KIND_REG){r=bus_word(s,dst,&val,true);if(r!=OAK_OK)return r;}
    else {
        r=address(s,dst,&a);if(r!=OAK_OK)return r;
        if(!s->bus.data_read||!s->bus.data_read(s->bus.opaque,a,&val))return OAK_MEMORY_FAULT;
    }
    uint16_t out;
    switch(i->op){
    case OAK_SET:out=val|imm;break;case OAK_RST:out=val&~imm;break;
    case OAK_CHNG:out=val^imm;break;
    case OAK_ADDV:out=val+imm;s->st0=(s->st0&~C)|((uint32_t)val+imm>0xffff?C:0);break;
    case OAK_SUBV:case OAK_CMPV:out=val-imm;s->st0=(s->st0&~C)|(val<imm?C:0);break;
    default:return OAK_UNSUPPORTED;
    }
    if(i->op!=OAK_CMPV){
        if(half>=0){unsigned shift=high?16:0;put_acc(s,half,(s->acc[half]&~(UINT64_C(0xffff)<<shift))|((uint64_t)out<<shift));}
        else if(dst->kind==OAK_KIND_REG){if(!reg_write(s,dst->reg,out))return OAK_UNSUPPORTED;}
        else if(!s->bus.data_write||!s->bus.data_write(s->bus.opaque,a,out))return OAK_MEMORY_FAULT;
    }
    if(dst->kind!=OAK_KIND_REG||dst->reg!=OAK_REG_ST0||i->op==OAK_CMPV)
        s->st0=(s->st0&~(Z|M))|(out==0?Z:0)|(out&0x8000?M:0);
    return OAK_OK;
}
static OakResult multiply(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=i->args;unsigned op=i->op;
    uint16_t x,y;int d=-1;OakResult r;
    if(op==OAK_SQR||op==OAK_SQRA) {
        r=read_op(s,o,&x);if(r!=OAK_OK)return r;y=x;
        if(op==OAK_SQRA){d=acc_index(o[i->nargs-1].reg);if(d<0||d>1)return OAK_UNSUPPORTED;}
    } else {
        bool accumulate=op!=OAK_MPY&&op!=OAK_MPYI&&op!=OAK_MPYSU;
        unsigned num=i->nargs;
        if(accumulate){d=acc_index(o[--num].reg);if(d<0||d>1)return OAK_UNSUPPORTED;}
        if(num==1&&i->form==OAK_ALM_MSU){y=s->reg[OAK_REG_Y];r=read_op(s,o,&x);if(r!=OAK_OK)return r;}
        else if(num==2) {
            if(o[0].kind==OAK_KIND_REG&&o[0].reg==OAK_REG_Y)y=s->reg[OAK_REG_Y];
            else if(o[0].kind==OAK_KIND_INDIRECT){r=read_op(s,o,&y);if(r!=OAK_OK)return r;}
            else return OAK_UNSUPPORTED;
            r=read_op(s,o+1,&x);if(r!=OAK_OK)return r;
        }else return OAK_UNSUPPORTED;
    }
    if(d>=0){
        uint64_t p=product_value(s);
        if(op==OAK_MAA||op==OAK_MAASU){
            int64_t z=sign36(p);z=z>=0?z/65536:-((-z+65535)/65536);p=(uint64_t)z&MASK36;
        }
        put_acc(s,d,addsub(s,s->acc[d],p,op==OAK_MSU));
    }
    int64_t ys=(op==OAK_MACUS||op==OAK_MACUU)?y:sign16(y);
    int64_t xs=(op==OAK_MPYSU||op==OAK_MACSU||op==OAK_MACUU||op==OAK_MAASU)?x:sign16(x);
    s->reg[OAK_REG_Y]=y;s->reg[OAK_REG_X]=x;s->product=(uint32_t)(ys*xs);
    s->product_unsigned=op==OAK_MACUU;
    return OAK_OK;
}
static OakResult minmax(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=i->args;
    int a=acc_index(o[0].reg);
    if(a<0||a>1||o[1].kind!=OAK_KIND_INDIRECT||o[1].reg!=OAK_REG_R0)return OAK_UNSUPPORTED;
    uint16_t old=s->reg[OAK_REG_R0],updated;
    if(!pointer_next(s,OAK_REG_R0,o[1].mode,false,&updated))return OAK_UNSUPPORTED;
    uint64_t candidate;
    if(i->op==OAK_MAXD){
        uint16_t word;
        if(!s->bus.data_read||!s->bus.data_read(s->bus.opaque,old,&word))return OAK_MEMORY_FAULT;
        candidate=(uint64_t)sign16(word)&MASK36;
    }else candidate=s->acc[a^1];
    int64_t x=sign36(candidate),y=sign36(s->acc[a]);
    bool take;
    if(i->op==OAK_MIN)take=i->cond==6?x<=y:x<y;
    else take=i->cond==4?x>=y:x>y;
    s->st0=(s->st0&~M)|(take?M:0);
    if(take){put_acc(s,a,candidate);s->reg[OAK_REG_MIXP]=old;}
    s->reg[OAK_REG_R0]=updated;return OAK_OK;
}
static OakResult division_step(OakCPU *s,const OakInstruction *i) {
    uint16_t divisor;OakResult r=read_op(s,&i->args[0],&divisor);
    int a=acc_index(i->args[1].reg);
    if(r!=OAK_OK)return r;
    if(a<0||a>1)return OAK_UNSUPPORTED;
    int64_t difference=sign36(s->acc[a])-(int64_t)divisor*32768;
    uint64_t v=difference<0?s->acc[a]*2:(uint64_t)difference*2+1;
    v&=MASK36;update_flags(s,v,Z|M|N|E);put_acc(s,a,v);return OAK_OK;
}
static OakResult move_round(OakCPU *s,const OakInstruction *i) {
    const OakOperand *o=i->args;int a=acc_index(o[0].reg),d=acc_index(o[1].reg);
    if(d<0||d>1||a>1)return OAK_UNSUPPORTED;
    uint64_t v;
    if(a>=0)v=s->acc[a];
    else {uint16_t w;OakResult r=read_op(s,o,&w);if(r!=OAK_OK)return r;v=(uint64_t)sign16(w)&MASK36;}
    put_acc(s,d,addsub(s,v,0x8000,false));return OAK_OK;
}
static OakResult push(OakCPU *s,uint16_t v) {
    uint16_t a=s->reg[OAK_REG_SP]-1;
    if(!s->bus.data_write||!s->bus.data_write(s->bus.opaque,a,v))return OAK_MEMORY_FAULT;
    s->reg[OAK_REG_SP]=a;return OAK_OK;
}
static OakResult context_switch(OakCPU *s,bool restore,unsigned owner) {
    if(restore) {
        if(!s->shadow_valid||s->shadow_owner!=owner)return OAK_UNSUPPORTED;
    } else {
        if(s->shadow_valid)return OAK_UNSUPPORTED;
        s->shadow_st0=s->st0&0x0ffd;s->shadow_st1=s->st1&0x0c00;
        s->shadow_st2=s->st2&0xff;s->shadow_valid=true;s->shadow_owner=owner;
    }
    uint8_t page=(uint8_t)s->st1;
    s->st1=(s->st1&~0xff)|s->shadow_page;s->shadow_page=page;
    uint64_t a=s->acc[1],b=s->acc[3];put_acc(s,1,b);put_acc(s,3,a);
    if(restore) {
        s->st0=(s->st0&~0x0ffd)|s->shadow_st0;
        s->st1=(s->st1&~0x0c00)|s->shadow_st1;
        s->st2=(s->st2&~0xff)|s->shadow_st2;s->shadow_valid=false;
    } else update_flags(s,b,Z|M|N|E);
    return OAK_OK;
}
/* A hardware interrupt suspends the current repeat sequence. Restore it
 * after returning to the interrupted PC; ISR loops run independently.
 * Physical C60 interrupt test checks every turn of a four-turn block. */
static void suspend_irq_loop(OakCPU *s,unsigned level){
    OakIrqLoop *l=&s->irq_loop[level];
    l->repeat_pc=s->repeat_pc;l->repeat_remaining=s->repeat_remaining;
    l->block_depth=s->block_depth;l->lc_latch=s->lc_latch;
    memcpy(l->blocks,s->blocks,sizeof(l->blocks));
    s->repeat_remaining=0;s->block_depth=0;
}
static void restore_irq_loop(OakCPU *s){
    OakIrqLoop *l=&s->irq_loop[--s->irq_depth];
    s->repeat_pc=l->repeat_pc;s->repeat_remaining=l->repeat_remaining;
    s->block_depth=l->block_depth;s->lc_latch=l->lc_latch;
    memcpy(s->blocks,l->blocks,sizeof(l->blocks));
}
OakResult oak_accept_irq(OakCPU *cpu,unsigned inputs,bool *accepted) {
    static const unsigned pending[]={1<<14,1<<15,1<<13};
    static const uint16_t vector[]={6,14,22};
    OakCPU s=*cpu;*accepted=false;
    s.st2&=~0xe000;
    for(unsigned n=0;n<3;n++)if(inputs&(1u<<n))s.st2|=pending[n];
    /* Pending pipeline transfer is not interruptible. */
    if(s.delay_slots||s.trap_active||!(s.st0&IE)){*cpu=s;return OAK_OK;}
    for(unsigned n=0;n<3;n++) {
        bool mask=n<2?!!(s.st0&(1u<<(n+2))):!!(s.st2&0x40);
        if(!(inputs&(1u<<n))||!mask)continue;
        if(s.irq_write_delay_candidate&&(s.irq_write_delay_mask&(1u<<n))){
            s.irq_write_delay_blocked++;continue;
        }
        if(s.irq_depth>=4)return OAK_UNSUPPORTED;
        bool context=!!(s.icr&(1u<<(n+1)));
        if(context&&s.shadow_valid)return OAK_UNSUPPORTED;
        OakResult r=push(&s,s.pc);if(r!=OAK_OK)return r;
        if(context){r=context_switch(&s,false,s.irq_depth+1);if(r!=OAK_OK)return r;}
        s.irq_sp[s.irq_depth]=s.reg[OAK_REG_SP];s.irq_context[s.irq_depth]=context;
        suspend_irq_loop(&s,s.irq_depth);s.irq_depth++;s.st0&=~IE;s.pc=vector[n];s.cycles++;
        s.irq_write_delay_mask=0;
        *cpu=s;*accepted=true;return OAK_OK;
    }
    *cpu=s;return OAK_OK;
}
void oak_init(OakCPU *s,const OakBus *bus) {
    memset(s,0,sizeof(*s));
    if(bus)s->bus=*bus;
}
OakResult oak_step(OakCPU *cpu) {
    if(!cpu->bus.program_read)return OAK_MEMORY_FAULT;
    uint16_t first,second;
    if(!cpu->bus.program_read(cpu->bus.opaque,cpu->pc,&first))return OAK_MEMORY_FAULT;
    OakInstruction i;
    OakResult e=oak_decode(cpu->pc,first,false,0,&i);
    if(e==OAK_TRUNCATED) {
        if(!cpu->bus.program_read(cpu->bus.opaque,(uint16_t)(cpu->pc+1),&second))return OAK_MEMORY_FAULT;
        e=oak_decode(cpu->pc,first,true,second,&i);
    }
    if(e!=OAK_OK)return e;
    OakCPU s=*cpu;uint16_t next=(uint16_t)(s.pc+i.words);
    uint8_t old_delay=s.delay_slots;
    bool repeated=s.repeat_remaining&&s.pc==s.repeat_pc;
    uint8_t old_depth=s.block_depth;
    if(old_delay) {
        if(!s.delay_return&&i.op!=OAK_NOP)return OAK_UNSUPPORTED;
        if(s.delay_return) {
            /* AT75C RETD/RETID: execute two ordinary cycles before jump;
             * pipeline-breaking operations cannot occupy these slots. */
            if(loop_control(i.op)||i.cycles>2)return OAK_UNSUPPORTED;
            for(unsigned n=0;n<i.nargs;n++)if(i.args[n].reg==OAK_REG_PC)return OAK_UNSUPPORTED;
        }
    }
    if(repeated&&(loop_control(i.op)||i.words!=1))return OAK_UNSUPPORTED;
    unsigned ticks=i.cycles;
    const OakOperand *o=i.args;
    switch(i.op) {
    case OAK_NOP:break;
    case OAK_REP: {
        uint16_t count,w;OakInstruction following;
        if(s.repeat_remaining)return OAK_UNSUPPORTED;
        e=bus_word(&s,o,&count,true);if(e!=OAK_OK)return e;
        if(!s.bus.program_read(s.bus.opaque,next,&w))return OAK_MEMORY_FAULT;
        if(oak_decode(next,w,false,0,&following)!=OAK_OK||following.words!=1||
           loop_control(following.op))return OAK_UNSUPPORTED;
        s.repeat_pc=next;s.repeat_remaining=(uint32_t)count+1;break;
    }
    case OAK_BKREP: {
        uint16_t count;
        if(s.block_depth>=4||i.nargs!=2||o[1].kind!=OAK_KIND_PROGRAM||o[1].value<next)return OAK_UNSUPPORTED;
        e=bus_word(&s,o,&count,true);if(e!=OAK_OK)return e;
        OakBlock *b=&s.blocks[s.block_depth++];
        b->first=next;b->last=(uint16_t)o[1].value;b->remaining=(uint32_t)count+1;s.lc_latch=count;break;
    }
    case OAK_BREAK:
        if(!s.block_depth)return OAK_UNSUPPORTED;
        s.block_depth--;break;
    case OAK_CNTX:e=context_switch(&s,!!o[0].value,s.irq_depth);break;
    case OAK_TRAP:
        if(s.trap_active||old_delay||repeated)return OAK_UNSUPPORTED;
        e=push(&s,next);
        if(e==OAK_OK){
            s.dvm=next;s.trap_sp=s.reg[OAK_REG_SP];s.trap_active=true;
            next=2;ticks=2;
        }break;
    case OAK_MODR: {
        uint16_t updated;
        if(i.nargs!=2||o[0].kind!=OAK_KIND_INDIRECT||
           !pointer_next(&s,o[0].reg,o[0].mode,!!o[1].value,&updated))return OAK_UNSUPPORTED;
        s.reg[o[0].reg]=updated;s.st0=(s.st0&~R)|(updated==0?R:0);
        break;
    }
    case OAK_BANKE: {
        static const unsigned regs[]={OAK_REG_CFGI,OAK_REG_R4,OAK_REG_R1,OAK_REG_R0};
        for(unsigned n=0;n<4;n++)if(o[0].value&(1u<<n)){
            uint16_t tmp=s.reg[regs[n]];s.reg[regs[n]]=s.alternate[n];s.alternate[n]=tmp;
        }break;
    }
    case OAK_COPY:
        if(condition(&s,i.cond)){
            int a=acc_index(o[0].reg);if(a<0||a>1)return OAK_UNSUPPORTED;
            uint64_t v=s.acc[a^1];update_flags(&s,v,Z|M|N|E);put_acc(&s,a,v);
        }break;
    case OAK_SWAP: {
        static const uint8_t routes[14][3]={{0,2,0},{0,3,0},{1,2,1},{1,3,1},
            {0,2,0},{0,3,0},{0,2,1},{0,3,1},{1,2,0},{1,3,0},
            {2,0,3},{2,1,3},{3,0,2},{3,1,2}};
        unsigned sel=o[0].value;if(sel>=14)return OAK_UNSUPPORTED;
        unsigned a=routes[sel][0],b=routes[sel][1],c=routes[sel][2],flag_a;
        uint64_t av=s.acc[a],bv=s.acc[b];
        if(sel<4){put_acc(&s,a,bv);put_acc(&s,b,av);flag_a=a;}
        else if(sel<6){
            unsigned other=b^1;uint64_t c1=s.acc[1],c2=s.acc[other];
            put_acc(&s,a,bv);put_acc(&s,b,av);put_acc(&s,1,c2);put_acc(&s,other,c1);flag_a=0;
        } else{
            put_acc(&s,c,bv);put_acc(&s,b,av);
            flag_a=c<2?c:b;
        }
        update_flags(&s,s.acc[flag_a],Z|M|N|E);break;
    }
    case OAK_EINT:s.st0|=IE;break;
    case OAK_DINT:s.st0&=~IE;break;
    case OAK_LPG:s.st1=(s.st1&0xff00)|(o[0].value&255);break;
    case OAK_LOAD:
        if(o[1].reg==OAK_REG_PS)s.st1=(s.st1&~0xc00)|((o[0].value&3)<<10);
        else if(o[1].reg==OAK_REG_MODI||o[1].reg==OAK_REG_MODJ||o[1].reg==OAK_REG_STEPI||o[1].reg==OAK_REG_STEPJ) {
            unsigned r=o[1].reg==OAK_REG_MODI||o[1].reg==OAK_REG_STEPI?OAK_REG_CFGI:OAK_REG_CFGJ;
            if(o[1].reg==OAK_REG_MODI||o[1].reg==OAK_REG_MODJ)s.reg[r]=(s.reg[r]&127)|((o[0].value&511)<<7);
            else s.reg[r]=(s.reg[r]&0xff80)|(o[0].value&127);
        } else return OAK_UNSUPPORTED;
        break;
    case OAK_MOV:
        if(i.form==OAK_MOV_EU&&i.nargs==3) {
            int a=acc_index(o[1].reg);uint16_t word;
            if(a<0||a>1)return OAK_UNSUPPORTED;
            e=read_op(&s,o,&word);
            if(e==OAK_OK){
                uint64_t value=(s.acc[a]&UINT64_C(0xf00000000))|((uint64_t)word<<16);
                update_flags(&s,value,Z|M|N|E);put_acc(&s,a,value);
            }
            break;
        }
        if(i.form!=OAK_MOV||i.nargs!=2)return OAK_UNSUPPORTED;
        if(o[1].kind==OAK_KIND_REG&&o[1].reg==OAK_REG_PC) {
            uint16_t w0,w1,target;
            unsigned slots=i.words==2?1:2;
            if(repeated||old_delay||!s.bus.program_read(s.bus.opaque,next,&w0)||w0||
               (slots==2&&(!s.bus.program_read(s.bus.opaque,(uint16_t)(next+1),&w1)||w1)))return OAK_UNSUPPORTED;
            e=bus_word(&s,o,&target,true);if(e!=OAK_OK)return e;
            s.delay_pc=target;s.delay_slots=slots;s.delay_return=false;s.delay_irq_return=false;s.delay_trap_return=false;
        }else e=move(&s,&i);
        break;
    case OAK_MOVP:case OAK_MOVD:
        if(i.nargs!=2)return OAK_UNSUPPORTED;
        if(i.op==OAK_MOVP&&o[1].kind==OAK_KIND_REG&&o[1].reg==OAK_REG_PC){
            uint16_t w0,w1,address,target;
            if(repeated||old_delay||!s.bus.program_read(s.bus.opaque,next,&w0)||
               !s.bus.program_read(s.bus.opaque,(uint16_t)(next+1),&w1)||w0||w1)return OAK_UNSUPPORTED;
            e=program_address(&s,o,&address);if(e!=OAK_OK)return e;
            if(!s.bus.program_read(s.bus.opaque,address,&target))return OAK_MEMORY_FAULT;
            s.delay_pc=target;s.delay_slots=2;s.delay_return=false;s.delay_irq_return=false;s.delay_trap_return=false;
        }else e=move_program(&s,&i);break;
    case OAK_TST0:case OAK_TST1:case OAK_TSTB:
        e=test_bits(&s,&i);break;
    case OAK_SHFC:case OAK_SHFI:case OAK_MOVS:case OAK_MOVSI:
        e=shift_instruction(&s,&i);break;
    case OAK_EXP:e=exponent_instruction(&s,&i);break;
    case OAK_MAX:case OAK_MIN:case OAK_MAXD:e=minmax(&s,&i);break;
    case OAK_DIVS:e=division_step(&s,&i);break;
    case OAK_MOVR:e=move_round(&s,&i);break;
    case OAK_NORM:e=normalize(&s,&i);break;
    case OAK_SET:case OAK_RST:case OAK_CHNG:case OAK_ADDV:case OAK_SUBV:case OAK_CMPV:
        e=word_alu(&s,&i);break;
    case OAK_MPY:case OAK_MPYI:case OAK_MPYSU:case OAK_MAC:case OAK_MACSU:case OAK_MACUS:
    case OAK_MACUU:case OAK_MAA:case OAK_MAASU:case OAK_MSU:case OAK_SQR:case OAK_SQRA:
        e=multiply(&s,&i);break;
    case OAK_SHR:case OAK_SHR4:case OAK_SHL:case OAK_SHL4:case OAK_ROR:case OAK_ROL:
        if(condition(&s,i.cond)){
            int a=acc_index(o[0].reg);if(a<0)return OAK_UNSUPPORTED;
            uint64_t v=s.acc[a];
            if(i.op==OAK_ROR||i.op==OAK_ROL)v=rotate(&s,v,i.op==OAK_ROL);
            else{
                int count=i.op==OAK_SHR?-1:i.op==OAK_SHR4?-4:i.op==OAK_SHL?1:4;
                e=shifter(&s,v,count,!!(s.st2&0x80),&v);
            }
            if(e==OAK_OK)put_acc(&s,a,v);
        }break;
    case OAK_ADD:case OAK_ADDH:case OAK_ADDL:case OAK_SUB:case OAK_SUBH:case OAK_SUBL:
    case OAK_CMP:case OAK_CMPU:case OAK_OR:case OAK_XOR:case OAK_AND:
        e=arithmetic(&s,&i);break;
    case OAK_CLR:case OAK_CLRR:case OAK_NOT:case OAK_INC:case OAK_DEC:case OAK_NEG:case OAK_RND:case OAK_PACR:
        if(condition(&s,i.cond)) {
            int a=acc_index(o[0].reg);if(a<0)return OAK_UNSUPPORTED;
            uint64_t v=s.acc[a];
            if(i.op==OAK_CLR||i.op==OAK_CLRR||i.op==OAK_NOT) {
                v=i.op==OAK_CLR?0:i.op==OAK_CLRR?0x8000:(~v&MASK36);
                update_flags(&s,v,Z|M|N|E);
            } else if(i.op==OAK_NEG)v=addsub(&s,0,v,true);
            else v=addsub(&s,i.op==OAK_PACR?product_value(&s):v,
                i.op==OAK_RND||i.op==OAK_PACR?0x8000:1,i.op==OAK_DEC);
            put_acc(&s,a,v);
        }break;
    case OAK_LIM: {
        int a=acc_index(o[0].reg),d=acc_index(o[i.nargs-1].reg);
        if(a<0||d<0||a>1||d>1)return OAK_UNSUPPORTED;
        uint64_t v=limit32(s.acc[a]);update_flags(&s,v,Z|M|N|E);
        if(v!=s.acc[a])s.st0|=L;
        put_acc(&s,d,v);break;
    }
    case OAK_PUSH: {
        uint16_t v;e=bus_word(&s,o,&v,false);
        if(e==OAK_OK)e=push(&s,v);break;
    }
    case OAK_POP: {
        uint16_t v,sp=s.reg[OAK_REG_SP];
        if(o[0].kind!=OAK_KIND_REG||o[0].reg==OAK_REG_SP)return OAK_UNSUPPORTED;
        if(!s.bus.data_read||!s.bus.data_read(s.bus.opaque,sp,&v))return OAK_MEMORY_FAULT;
        int a=acc_index(o[0].reg);bool high=false;int half=half_index(o[0].reg,&high);
        if(a>=0&&a<=1){
            uint64_t w=(uint64_t)sign16(v)&MASK36;update_flags(&s,w,Z|M|N|E);put_acc(&s,a,w);
        } else if(half>=0){
            uint64_t w=high?(uint64_t)((int64_t)sign16(v)*65536)&MASK36:v;
            update_flags(&s,w,Z|M|N|E);put_acc(&s,half,w);
        } else if(o[0].reg==OAK_REG_P){s.product=(s.product&0xffff)|((uint32_t)v<<16);s.product_unsigned=false;}
        else if(!reg_write(&s,o[0].reg,v))return OAK_UNSUPPORTED;
        s.reg[OAK_REG_SP]=sp+1;break;
    }
    case OAK_BR:case OAK_BRR:case OAK_CALL:case OAK_CALLR: {
        if(i.nargs!=1||o[0].kind!=OAK_KIND_PROGRAM)return OAK_UNSUPPORTED;
        bool take=condition(&s,i.cond);
        if(take) {
            if(i.op==OAK_CALL||i.op==OAK_CALLR)e=push(&s,next);
            next=(uint16_t)o[0].value;
        }
        ticks=(i.op==OAK_BR||i.op==OAK_CALL)?2+take:2;break;
    }
    case OAK_CALLA: {
        int a=acc_index(o[0].reg);if(a<0||a>1)return OAK_UNSUPPORTED;
        e=push(&s,next);next=(uint16_t)s.acc[a];break;
    }
    case OAK_RETD:case OAK_RETID: {
        uint16_t sp=s.reg[OAK_REG_SP],target;
        bool irq_return=s.irq_depth&&s.irq_sp[s.irq_depth-1]==sp;
        if(old_delay||repeated)return OAK_UNSUPPORTED;
        bool trap_return=s.trap_active&&s.trap_sp==sp;
        if(irq_return&&s.shadow_valid&&s.shadow_owner==s.irq_depth)return OAK_UNSUPPORTED;
        if(!s.bus.data_read||!s.bus.data_read(s.bus.opaque,sp,&target))return OAK_MEMORY_FAULT;
        s.reg[OAK_REG_SP]=(uint16_t)(sp+1);
        s.delay_pc=target;s.delay_slots=2;s.delay_return=true;s.delay_irq_return=irq_return;s.delay_trap_return=trap_return;
        if(i.op==OAK_RETID&&!trap_return)s.st0|=IE;
        ticks=1;break;
    }
    case OAK_RET:case OAK_RETS:case OAK_RETI: {
        bool take=i.op==OAK_RETS||condition(&s,i.cond);
        if(take) {
            uint16_t sp=s.reg[OAK_REG_SP];
            bool irq_return=s.irq_depth&&s.irq_sp[s.irq_depth-1]==sp;
            bool trap_return=s.trap_active&&s.trap_sp==sp;
            if(i.op==OAK_RETI&&irq_return&&s.irq_context[s.irq_depth-1]!=!!i.context)
                return OAK_UNSUPPORTED;
            if(irq_return&&s.shadow_valid&&s.shadow_owner==s.irq_depth&&!(i.op==OAK_RETI&&i.context))
                return OAK_UNSUPPORTED;
            if(!s.bus.data_read||!s.bus.data_read(s.bus.opaque,sp,&next))return OAK_MEMORY_FAULT;
            if(i.op==OAK_RETI&&i.context){e=context_switch(&s,true,s.irq_depth);if(e!=OAK_OK)return e;}
            s.reg[OAK_REG_SP]=(uint16_t)(sp+1+(i.op==OAK_RETS?o[0].value:0));
            if(irq_return)restore_irq_loop(&s);
            if(trap_return)s.trap_active=false;
            else if(i.op==OAK_RETI)s.st0|=IE;
        }
        ticks=take?3:2;break;
    }
    default:return OAK_UNSUPPORTED;
    }
    if(e!=OAK_OK)return e;
    if(old_delay){
        /* Measured test 659 completes a two-cycle MOV beginning in the last delay cycle. */
        s.delay_slots=(uint8_t)(old_delay>ticks?old_delay-ticks:0);
        if(!s.delay_slots){
            next=s.delay_pc;
            if(s.delay_irq_return)restore_irq_loop(&s);
            if(s.delay_trap_return)s.trap_active=false;
            s.delay_return=false;s.delay_irq_return=false;s.delay_trap_return=false;
        }
    }
    if(repeated&&--s.repeat_remaining)next=s.repeat_pc;
    if(old_depth&&old_depth==s.block_depth) {
        OakBlock *b=&s.blocks[s.block_depth-1];
        if((uint16_t)(s.pc+i.words-1)==b->last) {
            if(--b->remaining){next=b->first;s.lc_latch=(uint16_t)(b->remaining-1);}
            else {s.block_depth--;s.lc_latch=0;}
        }
    }
    /* AT75C OakDSPCore subsystem manual (1368C, p.167, Table 14):
     * long-immediate MOV ST0 defers INT0/1/2 for one subsequent cycle;
     * long-immediate MOV ST2 defers INT2 for one cycle. PMB7850 timing
     * equivalence is unmeasured: opt-in candidate, not a default change.
     * Restrict this first experiment to these two documented encodings. */
    s.irq_write_delay_mask=0;
    if(s.irq_write_delay_candidate&&i.op==OAK_MOV&&i.form==OAK_MOV&&
       i.words==2&&i.nargs==2&&o[0].kind==OAK_KIND_IMM&&o[1].kind==OAK_KIND_REG){
        if(o[1].reg==OAK_REG_ST0)s.irq_write_delay_mask=7;
        else if(o[1].reg==OAK_REG_ST2)s.irq_write_delay_mask=4;
        if(s.irq_write_delay_mask)s.irq_write_delay_armed++;
    }
    s.pc=next;s.cycles+=ticks;*cpu=s;return OAK_OK;
}
