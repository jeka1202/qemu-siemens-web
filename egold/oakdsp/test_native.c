/* SPDX-License-Identifier: MIT */
#include "oak_native.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef struct Fixture {
    const uint16_t *program;
    unsigned words;
    uint16_t shared[512], stack[16];
} Fixture;
static bool preg(void *opaque,uint16_t a,uint16_t *v) {
    Fixture *f=opaque;if(a>=f->words)return false;
    *v=f->program[a];return true;
}
static bool dread(void *opaque,uint16_t a,uint16_t *v) {
    Fixture *f=opaque;
    if(a>=0x2000&&a<0x2200){*v=f->shared[a-0x2000];return true;}
    if(a>=0xf0&&a<0x100){*v=f->stack[a-0xf0];return true;}
    return false;
}
static bool dwrite(void *opaque,uint16_t a,uint16_t v) {
    Fixture *f=opaque;
    if(a>=0x2000&&a<0x2200){f->shared[a-0x2000]=v;return true;}
    if(a>=0xf0&&a<0x100){f->stack[a-0xf0]=v;return true;}
    return false;
}
static void init(OakCPU *cpu,Fixture *f,const uint16_t *p,unsigned n) {
    memset(f,0,sizeof(*f));f->program=p;f->words=n;
    OakBus bus={f,preg,dread,NULL,dwrite};oak_init(cpu,&bus);
}
static void decode_test(void) {
    OakInstruction ins;
    unsigned counts[3]={0};
    for(unsigned w=0;w<65536;w++) {
        OakResult r=oak_decode(0x4000,w,true,0x4321,&ins);
        if(r==OAK_OK){assert(ins.words==1||ins.words==2);counts[ins.words]++;}
        else {assert(r==OAK_UNRECOGNIZED);counts[0]++;}
    }
    assert(counts[0]==6390&&counts[1]==55701&&counts[2]==3445);
    assert(oak_decode(0,0x41c0,false,0,&ins)==OAK_TRUNCATED);
    assert(oak_decode(0,0x41c0,true,0xabcd,&ins)==OAK_OK);
    assert(ins.op==OAK_CALL&&ins.words==2&&ins.args[0].value==0xabcd);
    assert(oak_decode(0x8000,0x57e0,false,0,&ins)==OAK_OK);
    assert(ins.op==OAK_BRR&&ins.args[0].value==0x7fff);
    assert(oak_decode(0,0x40df,false,0,&ins)==OAK_OK);
    assert(ins.op==OAK_MOVSI&&ins.args[2].value==-1);
}
static void roundtrip(void) {
    const uint16_t prog[]={0x0420,0x7210,0xc601,0x3811};
    Fixture f;OakCPU cpu;init(&cpu,&f,prog,4);
    f.shared[0x10]=41;
    for(int k=0;k<4;k++)assert(oak_step(&cpu)==OAK_OK);
    assert(f.shared[0x11]==42&&cpu.cycles==4);
    f.shared[0x10]=1234;cpu.pc=1;
    for(int k=0;k<3;k++)assert(oak_step(&cpu)==OAK_OK);
    assert(f.shared[0x11]==1235&&cpu.cycles==7);
    assert(oak_step(&cpu)==OAK_MEMORY_FAULT&&cpu.pc==4&&cpu.cycles==7);
}
static void control(void) {
    const uint16_t prog[]={0x5e0d,0x100,0x23ff,0x0420,0x2012,0x6412,0x41c0,9,0x43c0,0x4380,0x4580};
    Fixture f;OakCPU cpu;init(&cpu,&f,prog,11);
    const uint16_t path[]={0,2,3,4,5,6,9,10,8};
    for(int k=0;k<9;k++){assert(cpu.pc==path[k]);assert(oak_step(&cpu)==OAK_OK);}
    assert(cpu.reg[OAK_REG_R0]==0xffff&&cpu.reg[OAK_REG_R1]==0xffff);
    assert(f.shared[0x12]==0xffff&&f.stack[15]==8&&cpu.reg[OAK_REG_SP]==0x100);
    assert(cpu.pc==9&&cpu.cycles==14&&!(cpu.st0&2));
}
static void alu(void) {
    const uint16_t prog[]={0x25ff,0x21ff,0xc601,0x8cc0,0x0100,0xce01,0x86b4};
    Fixture f;OakCPU cpu;init(&cpu,&f,prog,7);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==UINT64_C(0xfffff0000));
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0xff);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0x100);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0x100&&(cpu.st0&0x800));
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0xff);
    OakCPU before=cpu;
    assert(oak_step(&cpu)==OAK_UNSUPPORTED&&!memcmp(&cpu,&before,sizeof(cpu)));
}
static void additional_isa(void) {
    Fixture f;OakCPU cpu;
    const uint16_t mult[]={0x08fe,0x8240,0x8240,0x4d82,0x5b0b};
    init(&cpu,&f,mult,5);cpu.reg[OAK_REG_Y]=3;cpu.reg[OAK_REG_R0]=4;
    assert(oak_step(&cpu)==OAK_OK&&cpu.product==0xfffffffa);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==UINT64_C(0xffffffffa)&&cpu.product==12);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==6);
    assert(oak_step(&cpu)==OAK_OK&&oak_step(&cpu)==OAK_OK&&cpu.acc[0]==24);
    const uint16_t scale[]={0x9440,0x0140,0x40c2};
    init(&cpu,&f,scale,3);cpu.reg[OAK_REG_R0]=0x800;
    assert(oak_step(&cpu)==OAK_OK&&cpu.reg[OAK_REG_SV]==3);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0x4000);
    cpu.reg[OAK_REG_R0]=0xfffe;
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==UINT64_C(0xffffffff8));
    const uint16_t bits[]={0x81ea,0x0040,0x81e8,0x000e};
    init(&cpu,&f,bits,4);
    assert(oak_step(&cpu)==OAK_OK&&cpu.st2==0x40);
    assert(oak_step(&cpu)==OAK_OK&&(cpu.st0&0x000e)==0x000e);
}
static void irq_context(void) {
    Fixture f;OakCPU cpu;bool accepted;
    const uint16_t prog[]={0,0,0,0,0,0,0x45c0,0};
    init(&cpu,&f,prog,8);
    cpu.pc=2;cpu.reg[OAK_REG_SP]=0x100;cpu.st0=6;
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&accepted&&cpu.pc==6);
    assert(f.stack[15]==2&&cpu.reg[OAK_REG_SP]==0xff&&!(cpu.st0&2));
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.reg[OAK_REG_SP]==0x100&&(cpu.st0&2));
    const uint16_t context[]={0,0,0,0,0,0,0x77d0,0x45d0};
    init(&cpu,&f,context,8);
    cpu.pc=2;cpu.reg[OAK_REG_SP]=0x100;cpu.st0=6;
    cpu.icr=2;cpu.acc[1]=0x1234;cpu.acc[3]=0x4567;
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&accepted&&cpu.acc[1]==0x4567);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[1]==0x4568);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.acc[1]==0x1234&&cpu.acc[3]==0x4568);
}
static void delayed_return(void) {
    Fixture f;OakCPU cpu;bool accepted;
    const uint16_t a[]={0x41c0,4,0,0,0xd780,0x67d0,0x67d0};
    init(&cpu,&f,a,7);cpu.reg[OAK_REG_SP]=0x100;
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==4);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==5&&cpu.reg[OAK_REG_SP]==0x100&&cpu.delay_slots==2);
    cpu.st0|=6;
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&!accepted);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==6&&cpu.acc[0]==1);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.acc[0]==2&&cpu.cycles==6);
    const uint16_t b[]={0x41c0,4,0,0,0xd780,0x5e00,0xface};
    init(&cpu,&f,b,7);cpu.reg[OAK_REG_SP]=0x100;
    assert(oak_step(&cpu)==OAK_OK&&oak_step(&cpu)==OAK_OK);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.reg[OAK_REG_R0]==0xface&&cpu.cycles==6);
    const uint16_t c[]={0,0,0,0,0,0,0xd7c0,0x67d0,0x67d0};
    init(&cpu,&f,c,9);cpu.pc=2;cpu.reg[OAK_REG_SP]=0x100;cpu.st0=6;
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&accepted);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==7&&(cpu.st0&2));
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&!accepted);
    assert(oak_step(&cpu)==OAK_OK&&oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.irq_depth==0);
}
static void measured_return_and_pop(void) {
    Fixture f;OakCPU cpu;
    /* egold-dev physical golden record 658: RETI after ordinary CALL
     * sets IE, unlike return from a TRAP frame. */
    const uint16_t p[]={0x41c0,4,0,0,0x45c0};
    init(&cpu,&f,p,5);cpu.reg[OAK_REG_SP]=0x100;
    assert(oak_step(&cpu)==OAK_OK&&oak_step(&cpu)==OAK_OK&&cpu.pc==2&&(cpu.st0&2));
    const uint16_t trap[]={0x0020,0,0x45c0};
    init(&cpu,&f,trap,3);cpu.reg[OAK_REG_SP]=0x100;
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&cpu.trap_active&&cpu.dvm==1);
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==1&&!cpu.trap_active&&!(cpu.st0&2));
    const uint16_t pop[]={0x5e7a,0x5e7c,0x5e78,0x5e6b,0x5e7e};
    init(&cpu,&f,pop,5);cpu.reg[OAK_REG_SP]=0xf0;
    for(unsigned i=0;i<5;i++)f.stack[i]=0x8421;
    cpu.acc[0]=0x17fffffff;
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==0x8421);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==UINT64_C(0xf84210000));
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==UINT64_C(0xfffff8421));
    cpu.product=0x12345678;
    assert(oak_step(&cpu)==OAK_OK&&cpu.product==0x84215678);
    assert(oak_step(&cpu)==OAK_OK&&cpu.lc_latch==0x8421);
    const uint16_t copy[]={0x67f0,0x4986};
    init(&cpu,&f,copy,2);cpu.acc[0]=1;cpu.acc[1]=2;cpu.acc[2]=3;
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==2);
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==2&&cpu.acc[2]==2&&cpu.acc[1]==3);
}
static void measured_division_and_maximum(void) {
    Fixture f;OakCPU cpu;
    /* Physical golden case 199: 0x7fff / 3 through sixteen DIVS. */
    const uint16_t div[]={0x0c0f,0x0e00};
    init(&cpu,&f,div,2);cpu.st1=0x20;cpu.acc[0]=0x7fff;f.shared[0]=3;
    assert(oak_step(&cpu)==OAK_OK);
    for(unsigned n=0;n<16;n++)assert(oak_step(&cpu)==OAK_OK);
    assert(cpu.acc[0]==0x12aaa&&cpu.pc==2);
    /* Physical golden case 202: MAXD takes 1, latches 0x2000 and decrements. */
    const uint16_t max[]={0x8070};
    init(&cpu,&f,max,1);cpu.reg[OAK_REG_R0]=0x2000;f.shared[0]=1;
    assert(oak_step(&cpu)==OAK_OK&&cpu.acc[0]==1&&(cpu.st0&0x400));
    assert(cpu.reg[OAK_REG_R0]==0x1fff&&cpu.reg[OAK_REG_MIXP]==0x2000);
}
static uint16_t immediate_status_move(unsigned reg,uint16_t value) {
    OakInstruction ins;
    for(unsigned w=0;w<65536;w++){
        if(oak_decode(0,(uint16_t)w,true,value,&ins)==OAK_OK&&
           ins.op==OAK_MOV&&ins.form==OAK_MOV&&ins.words==2&&ins.nargs==2&&
           ins.args[0].kind==OAK_KIND_IMM&&(uint16_t)ins.args[0].value==value&&
           ins.args[1].kind==OAK_KIND_REG&&ins.args[1].reg==reg)return (uint16_t)w;
    }
    assert(!"Missing documented masked status write");
    return 0;
}
static void immediate_status_irq_delay(void) {
    Fixture f;OakCPU cpu;bool accepted;
    uint16_t p[]={immediate_status_move(OAK_REG_ST0,6),6,0};
    /* Default behavior: no new extra inhibition. */
    init(&cpu,&f,p,3);cpu.reg[OAK_REG_SP]=0x100;
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==2&&(cpu.st0&6)==6);
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&accepted&&cpu.pc==6);
    /* Candidate: a pending request remains visible but waits one cycle. */
    init(&cpu,&f,p,3);cpu.reg[OAK_REG_SP]=0x100;cpu.irq_write_delay_candidate=true;
    assert(oak_step(&cpu)==OAK_OK&&cpu.irq_write_delay_mask==7);
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&!accepted&&cpu.pc==2&&(cpu.st2&0x4000));
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==3&&!cpu.irq_write_delay_mask);
    assert(oak_accept_irq(&cpu,1,&accepted)==OAK_OK&&accepted&&cpu.pc==6&&f.stack[15]==3);
    /* ST2 inhibits only INT2. INT0 is not delayed by that write. */
    p[0]=immediate_status_move(OAK_REG_ST2,0x40);p[1]=0x40;
    init(&cpu,&f,p,3);cpu.reg[OAK_REG_SP]=0x100;cpu.st0=6;cpu.irq_write_delay_candidate=true;
    assert(oak_step(&cpu)==OAK_OK&&cpu.irq_write_delay_mask==4);
    assert(oak_accept_irq(&cpu,4,&accepted)==OAK_OK&&!accepted&&cpu.pc==2&&(cpu.st2&0x2000));
    assert(oak_step(&cpu)==OAK_OK&&cpu.pc==3);
    assert(oak_accept_irq(&cpu,4,&accepted)==OAK_OK&&accepted&&cpu.pc==22&&f.stack[15]==3);
    init(&cpu,&f,p,3);cpu.reg[OAK_REG_SP]=0x100;cpu.st0=6;cpu.irq_write_delay_candidate=true;
    assert(oak_step(&cpu)==OAK_OK&&cpu.irq_write_delay_mask==4);
    assert(oak_accept_irq(&cpu,5,&accepted)==OAK_OK&&accepted&&cpu.pc==6&&!cpu.irq_write_delay_mask);
    puts("Optional long-immediate ST0/ST2 IRQ delay: default, pending bits, one cycle, line selection passed");
}
int main(void) {
    decode_test();roundtrip();control();alu();additional_isa();irq_context();delayed_return();measured_return_and_pop();measured_division_and_maximum();immediate_status_irq_delay();
    puts("Native Oak: 65536 first-word classification, shared RAM execution, stack/control, arithmetic and fault atomicity passed");
    return 0;
}
