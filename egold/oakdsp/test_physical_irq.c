/* SPDX-License-Identifier: MIT
 * Exercise physical C60 interrupt and idle programs through the real public
 * Mask ROM loader. Inputs are upstream public synthetic test images only.
 */
#include "pmb7850_dsp.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>

#define RECORD_WORDS 35
#define CASES 915
#define SHARD_CASES 14
#define SHARDS 66
#define DONE_WORD 0x1f0
typedef struct Host {
    uint16_t shared[512];
    bool written[512],capture;
} Host;
static bool shared_read(void *opaque,uint16_t a,uint16_t *v) {
    Host *h=opaque;if(a>=512)return false;*v=h->shared[a];return true;
}
static bool shared_write(void *opaque,uint16_t a,uint16_t v) {
    Host *h=opaque;if(a>=512)return false;
    h->shared[a]=v;if(h->capture)h->written[a]=true;return true;
}
static uint16_t *load(const char *path,size_t *words) {
    FILE *f=fopen(path,"rb");if(!f)return NULL;
    if(fseek(f,0,SEEK_END)!=0){fclose(f);return NULL;}
    long len=ftell(f);if(len<=0||len%2||fseek(f,0,SEEK_SET)!=0){fclose(f);return NULL;}
    *words=(size_t)len/2;uint16_t *w=malloc(*words*sizeof(*w));if(!w){fclose(f);return NULL;}
    for(size_t n=0;n<*words;n++){int a=fgetc(f),b=fgetc(f);if(a==EOF||b==EOF){free(w);fclose(f);return NULL;}w[n]=(uint16_t)(a|(b<<8));}
    fclose(f);return w;
}
static const char *fault_name(PMB7850DSP *s) {
    uint16_t a,b;OakInstruction ins;
    OakCPU *c=&s->cpu;
    if(!c->bus.program_read(c->bus.opaque,c->pc,&a))return "unmapped-program";
    OakResult r=oak_decode(c->pc,a,false,0,&ins);
    if(r==OAK_TRUNCATED&&c->bus.program_read(c->bus.opaque,(uint16_t)(c->pc+1),&b))
        r=oak_decode(c->pc,a,true,b,&ins);
    return r==OAK_OK?oak_form_name(ins.form):"unknown";
}
static bool until_wait(PMB7850DSP *s,unsigned budget) {
    for(unsigned n=0;n<budget;n++) {
        if(s->cpu.pc==0x104c&&!(s->flags&1)&&!(s->irq_flags[0]&1))return true;
        if(pmb7850_dsp_step(s)!=OAK_OK)return false;
    }
    return false;
}
static bool start(PMB7850DSP *s,Host *h,uint16_t command,uint16_t addr,uint16_t count,const uint16_t *payload) {
    if(s->flags&1||count>509)return false;
    h->shared[0]=command;h->shared[1]=addr;h->shared[2]=count;
    if(payload)memcpy(h->shared+3,payload,count*sizeof(*payload));
    pmb7850_dsp_mcu_set_flags(s,1);pmb7850_dsp_mcu_pulse(s,0);
    return true;
}

typedef uint8_t dsp_image_t;
#include "interrupts.inc"
#include "idle.inc"
static uint16_t word(const uint8_t *p){return p[0]|((uint16_t)p[1]<<8);}
static bool load_image(PMB7850DSP *s,Host *h,const uint8_t *p,size_t len){
    if(!until_wait(s,10000))return false;
    while(len>=4){
        uint16_t cmd=word(p),addr=word(p+2);p+=4;len-=4;
        if(cmd==2)return len==0&&start(s,h,2,addr,0,NULL);
        if(cmd>1||len<2)return false;
        uint16_t count=word(p);p+=2;len-=2;
        if(count>509||len<2u*count)return false;
        uint16_t payload[509];
        for(unsigned i=0;i<count;i++)payload[i]=word(p+i*2);
        if(!start(s,h,cmd,addr,count,payload)||!until_wait(s,30000))return false;
        p+=2u*count;len-=2u*count;
    }
    return false;
}
static bool run_irq(PMB7850DSP *s,Host *h){
    static const uint16_t expected[]={
        0xf001,
        0xf002,0xe002,0x1111,0,0x8000,0,
        0xf003,0xe000,0x2222,0,1,0,0xe001,0x1111,0,1,0,0xe002,0x1111,0,0x8000,0,
        0xf004,
        0xf104,0xe000,0x2222,0,1,0,
        0xf005,0xe000,0x2222,0,1,0,
        0xf006,0xe000,0x2222,1,1,0,0xe000,0x2222,2,1,0,0xe000,0x2222,3,1,0,0xe000,0x2222,4,1,0,4,0xffff
    };
    if(!load_image(s,h,DSP_INTERRUPTS_IMAGE,sizeof(DSP_INTERRUPTS_IMAGE)))return false;
    OakResult result=OAK_OK;
    for(unsigned n=0;n<100000&&h->shared[0x1ff]!=0xa55a;n++){
        result=pmb7850_dsp_step(s);if(result!=OAK_OK||s->stopped)break;
    }
    unsigned exact=0;
    for(size_t n=0;n<sizeof(expected)/sizeof(*expected);n++){
        if(h->shared[n]==expected[n])exact++;
        else if(n<64)printf("PHYS_IRQ_DIFF word=%zu actual=%04x expected=%04x\n",n,h->shared[n],expected[n]);
    }
    printf("PHYS_IRQ complete=%u exact=%u total=%zu entries=%llu stopclass=%s result=%u\n",
       h->shared[0x1ff]==0xa55a,exact,sizeof(expected)/sizeof(*expected),
       (unsigned long long)s->irq_entries,fault_name(s),result);
    return h->shared[0x1ff]==0xa55a&&exact==sizeof(expected)/sizeof(*expected);
}
static bool run_idle(PMB7850DSP *s,Host *h){
    if(!load_image(s,h,DSP_IDLE_IMAGE,sizeof(DSP_IDLE_IMAGE)))return false;
    for(unsigned n=0;n<50000&&!s->stopped;n++)if(pmb7850_dsp_step(s)!=OAK_OK)return false;
    bool parked=s->stopped&&h->shared[0x1f0]==1&&h->shared[0x1f1]==0;
    pmb7850_dsp_mcu_pulse(s,1);
    for(unsigned n=0;n<50000&&!h->shared[0x1f2];n++)if(pmb7850_dsp_step(s)!=OAK_OK)return false;
    bool woke=h->shared[0x1f1]==1&&h->shared[0x1f2]==1;
    printf("PHYS_IDLE parked=%u wakes_and_irq=%u\n",parked,woke);
    return parked&&woke;
}
/* Physical baseband.c event/window behavior, with no RF signal attached. */
static bool run_tpu_events(PMB7850DSP *s){
    OakBus *b=&s->cpu.bus;
    s->clock_requests=2;
    if(!b->data_write(s,0xe583,0x1000)||!b->data_write(s,0xe584,0x1050)||
       !b->data_write(s,0xe585,0x1100)||!b->data_write(s,0xe58b,0x1600)||
       !b->data_write(s,0xe58c,0x1650)||!b->data_write(s,0xe581,1))return false;
    pmb7850_dsp_tpu_event(s,1,true);
    pmb7850_dsp_advance_modules(s,384*50);
    bool eq=s->bb_regs[0]==3&&s->bb_regs[1]==0x1064&&(s->irq_flags[0]&0x40)&&(s->irq_flags[2]&1);
    pmb7850_dsp_advance_modules(s,384*50);
    pmb7850_dsp_tpu_event(s,6,false);
    eq=eq&&s->bb_regs[0]==0&&s->bb_regs[1]==0x10c8&&(s->irq_flags[0]&0x800)&&(s->irq_flags[2]&0x10);
    uint16_t ptr=s->bb_regs[1];
    pmb7850_dsp_tpu_event(s,1,false);pmb7850_dsp_advance_modules(s,384*50);
    bool no_rx=s->bb_regs[0]==2&&s->bb_regs[1]==ptr;
    pmb7850_dsp_tpu_event(s,6,false);
    s->xram[0x1600]=0x5a5a;s->xram[0x1650]=0x5a5a;
    pmb7850_dsp_tpu_event(s,3,true);pmb7850_dsp_advance_modules(s,384*100);
    bool sc=s->bb_regs[0]==16&&s->bb_regs[1]==0x1650&&(s->irq_flags[2]&8)&&s->xram[0x1600]==0&&s->xram[0x1650]==0x5a5a;
    pmb7850_dsp_tpu_event(s,6,false);
    pmb7850_dsp_tpu_event(s,7,false);bool tx=s->mod_regs[1]==1&&(s->irq_flags[0]&0x20);
    pmb7850_dsp_tpu_event(s,8,false);tx=tx&&s->mod_regs[1]==0&&(s->irq_flags[0]&0x400);
    pmb7850_dsp_tpu_event(s,14,false);bool events=(s->irq_flags[1]&0x10)!=0;
    pmb7850_dsp_tpu_event(s,15,false);events=events&&(s->irq_flags[1]&0x210)==0x210;
    printf("PHYS_TPU_WINDOW eq=%u no_rx=%u sc=%u tx=%u events=%u\n",eq,no_rx,sc,tx,events);
    return eq&&no_rx&&sc&&tx&&events;
}
int main(int argc,char**argv){
    if(argc!=3)return 2;
    size_t np,nd;uint16_t *prom=load(argv[1],&np),*drom=load(argv[2],&nd);
    if(!prom||!drom||np!=0xf000||nd!=0x9000)return 2;
    PMB7850DSP *s=calloc(1,sizeof(*s));if(!s)return 2;
    Host h={0};
    pmb7850_dsp_init(s,prom,drom,0xa030,shared_read,shared_write,&h);
    bool irq=run_irq(s,&h);
    memset(&h,0,sizeof(h));
    pmb7850_dsp_init(s,prom,drom,0xa030,shared_read,shared_write,&h);
    bool idle=run_idle(s,&h);
    printf("PHYS_IRQ_IDLE irq=%u idle=%u\n",irq,idle);
    pmb7850_dsp_reset(s);bool tpu=run_tpu_events(s);
    free(s);free(prom);free(drom);
    return irq&&idle&&tpu?0:1;
}
