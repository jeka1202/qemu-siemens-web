/* SPDX-License-Identifier: MIT */
#include "pmb7850_dsp.h"
#include <string.h>

static bool program_read(void *opaque,uint16_t a,uint16_t *v) {
    PMB7850DSP *s=opaque;
    /* Measured immutable reset vector. Program ROM not copied or synthesized. */
    if(a==0)*v=0x4180;
    else if(a==1)*v=0x1002;
    else if(a<PMB7850_PRAM_WORDS)*v=s->pram[a];
    else if(s->prom)*v=s->prom[a-PMB7850_PRAM_WORDS];
    else return false;
    return true;
}
static bool program_write(void *opaque,uint16_t a,uint16_t v) {
    PMB7850DSP *s=opaque;
    if(a>=PMB7850_PRAM_WORDS)return false;
    if(a>1)s->pram[a]=v; /* immutable vector ignores writes, as measured */
    return true;
}
static bool data_read(void *opaque,uint16_t a,uint16_t *v) {
    PMB7850DSP *s=opaque;
    if(a<PMB7850_XRAM_WORDS)*v=s->xram[a];
    else if(a>=0x4000&&a<0xd000&&s->drom)*v=s->drom[a-0x4000];
    else if(a>=0xe000&&a<0xe200)
        return s->shared_read&&s->shared_read(s->shared_opaque,a-0xe000,v);
    else if(a>=0xf800)*v=s->yram[a-0xf800];
    else if(a>=0xe501&&a<=0xe50c&&((a-0xe501)&3)<2) {
        unsigned n=(a-0xe501)>>2;
        *v=((a-0xe501)&1)?s->irq_enable[n]:s->irq_flags[n];
    } else if(a==0xe50d)*v=s->tomcu;
    else if(a==0xe599)*v=s->flags;
    else if(a==0xe59c)*v=pmb7850_dsp_sem_status(s,1);
    else if(a==0xe59f)*v=s->debug;
    else if(a==0xe5a1)*v=s->hardware_id;
    else return false;
    return true;
}
static bool data_write(void *opaque,uint16_t a,uint16_t v) {
    PMB7850DSP *s=opaque;
    if(a<PMB7850_XRAM_WORDS)s->xram[a]=v;
    else if(a>=0xe000&&a<0xe200)
        return s->shared_write&&s->shared_write(s->shared_opaque,a-0xe000,v);
    else if(a>=0xf800)s->yram[a-0xf800]=v;
    else if(a>=0xe501&&a<=0xe50c) {
        unsigned n=(a-0xe501)>>2;
        switch((a-0xe501)&3) {
        case 1:s->irq_enable[n]=v;break;
        case 2:s->irq_flags[n]&=~v;break;
        case 3:s->irq_flags[n]|=v;break;
        default:return false;
        }
    } else if(a==0xe50d) {
        s->tomcu^=v&7;
        for(unsigned n=0;n<3;n++)if((v&(1u<<n))&&s->host_irq)s->host_irq(s->host_irq_opaque,n);
    } else if(a==0xe59a)s->flags|=v;
    else if(a==0xe59b)s->flags&=~v;
    else if(a==0xe59d)pmb7850_dsp_sem_request(s,1,v);
    else if(a==0xe59e)pmb7850_dsp_sem_release(s,1,v);
    else if(a==0xe59f)s->debug=v&1;
    else if(a==0xe5a0)s->stopped=!!(v&1);
    else return false;
    return true;
}
void pmb7850_dsp_reset(PMB7850DSP *s) {
    OakBus bus={s,program_read,data_read,program_write,data_write};
    oak_init(&s->cpu,&bus);
    s->flags=0;s->debug=0;s->tomcu=0;s->stopped=false;
    memset(s->sem_owner,0,sizeof(s->sem_owner));
    memset(s->sem_wait,0,sizeof(s->sem_wait));
    memset(s->irq_flags,0,sizeof(s->irq_flags));
    memset(s->irq_enable,0,sizeof(s->irq_enable));
    /* Cold memory initialized on creation; reset does not clear RAM. */
}
void pmb7850_dsp_init(PMB7850DSP *s,const uint16_t *p,const uint16_t *d,uint16_t hw,
                     OakRead read,OakWrite write,void *opaque) {
    memset(s,0,sizeof(*s));s->prom=p;s->drom=d;s->hardware_id=hw;
    s->shared_read=read;s->shared_write=write;s->shared_opaque=opaque;
    pmb7850_dsp_reset(s);
}
void pmb7850_dsp_mcu_set_flags(PMB7850DSP *s,uint16_t v){s->flags|=v;}
void pmb7850_dsp_mcu_clear_flags(PMB7850DSP *s,uint16_t v){s->flags&=~v;}
void pmb7850_dsp_mcu_pulse(PMB7850DSP *s,unsigned line) {
    if(line<3)s->irq_flags[0]|=1u<<line;
    else if(line==3)s->irq_flags[1]|=1;
    if(line<4)s->stopped=false;
}
OakResult pmb7850_dsp_step(PMB7850DSP *s){
    unsigned inputs=0;bool accepted;
    for(unsigned n=0;n<3;n++)if(s->irq_flags[n]&s->irq_enable[n])inputs|=1u<<n;
    OakResult r=oak_accept_irq(&s->cpu,inputs,&accepted);
    if(r!=OAK_OK||accepted)return r;
    return oak_step(&s->cpu);
}

/* Measured ownership and waiting transfer in egold-dev unit/dsp/mcs.c.
 * Free-state readback is provisional; no device secrets or command responses. */
void pmb7850_dsp_sem_request(PMB7850DSP *s,unsigned side,uint16_t mask) {
    if(side>1)return;
    unsigned other=side^1;
    s->sem_wait[side]|=mask&s->sem_owner[other];
    s->sem_owner[side]|=mask&~s->sem_owner[other];
}
void pmb7850_dsp_sem_release(PMB7850DSP *s,unsigned side,uint16_t mask) {
    if(side>1)return;
    unsigned other=side^1;
    uint16_t released=s->sem_owner[side]&mask;
    uint16_t transfer=released&s->sem_wait[other];
    s->sem_owner[side]&=~released;s->sem_wait[side]&=~mask;
    s->sem_owner[other]|=transfer;s->sem_wait[other]&=~transfer;
}
uint16_t pmb7850_dsp_sem_status(const PMB7850DSP *s,unsigned side) {
    return side<2?(uint16_t)~s->sem_owner[side]:0xffff;
}
