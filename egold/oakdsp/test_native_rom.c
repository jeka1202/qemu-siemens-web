/* SPDX-License-Identifier: MIT */
#include "pmb7850_dsp.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct Host {uint16_t words[PMB7850_SHARED_WORDS];unsigned startup_writes;uint16_t mcu_word;} Host;
static bool shared_read(void *opaque,uint16_t addr,uint16_t *v) {
    Host *h=opaque;if(addr>=PMB7850_SHARED_WORDS)return false;*v=h->words[addr];return true;
}
static bool shared_write(void *opaque,uint16_t addr,uint16_t v) {
    Host *h=opaque;if(addr>=PMB7850_SHARED_WORDS)return false;
    h->words[addr]=v;if(addr<2)h->startup_writes++;return true;
}
static bool mcu_transfer(void *opaque,uint32_t addr,unsigned direction,uint16_t *v) {
    Host *h=opaque;
    if(addr!=0xf600)return false;
    if(direction==3)*v=h->mcu_word;
    else if(direction==1||direction==2)h->mcu_word=*v;
    else return false;
    return true;
}
static uint16_t *load(const char *name,unsigned words) {
    FILE *f=fopen(name,"rb");assert(f);
    uint16_t *out=malloc(words*sizeof(*out));assert(out);
    for(unsigned i=0;i<words;i++){int a=fgetc(f),b=fgetc(f);assert(a!=EOF&&b!=EOF);out[i]=(uint16_t)(a|(b<<8));}
    assert(fgetc(f)==EOF);fclose(f);return out;
}
static unsigned wait(PMB7850DSP *s,Host *host,bool require_startup) {
    for(unsigned n=0;n<40000;n++) {
        if(s->cpu.pc==0x104c&&!(s->flags&1)&&(!require_startup||host->startup_writes==2))
            return n;
        OakResult r=pmb7850_dsp_step(s);
        if(r!=OAK_OK){fprintf(stderr,"Native original ROM halted pc=%04x result=%u step=%u\n",s->cpu.pc,(unsigned)r,n);exit(1);}
    }
    fprintf(stderr,"Native original ROM exceeded instruction budget\n");exit(1);
}
static void submit(PMB7850DSP *s,Host *h,uint16_t c,uint16_t a,uint16_t n) {
    assert(!(s->flags&1));h->words[0]=c;h->words[1]=a;h->words[2]=n;
    pmb7850_dsp_mcu_set_flags(s,1);pmb7850_dsp_mcu_pulse(s,0);
}
static void write_data_word(PMB7850DSP *s,Host *h,uint16_t addr,uint16_t value) {
    h->words[3]=value;submit(s,h,1,addr,1);wait(s,h,false);
}
static uint16_t read_data_word(PMB7850DSP *s,Host *h,uint16_t addr) {
    submit(s,h,4,addr,1);wait(s,h,false);return h->words[3];
}
int main(int argc,char **argv) {
    assert(argc==3);
    uint16_t *p=load(argv[1],PMB7850_PROM_WORDS),*d=load(argv[2],PMB7850_DROM_WORDS);
    Host host={0};PMB7850DSP *s=calloc(1,sizeof(*s));assert(s);
    pmb7850_dsp_init(s,p,d,0xa030,shared_read,shared_write,&host);
    unsigned n=wait(s,&host,true);
    assert(host.words[0]==0x1203&&host.words[1]==0xa030);
    printf("Native original DSP reached wait after %u instructions, %llu nominal cycles\n",n,(unsigned long long)s->cpu.cycles);
    submit(s,&host,3,0x1000,3);n=wait(s,&host,false);
    for(unsigned i=0;i<3;i++)assert(host.words[3+i]==p[i]);
    printf("Native original PREAD: %u instructions, 3 matching words\n",n);
    submit(s,&host,4,0x4000,3);n=wait(s,&host,false);
    for(unsigned i=0;i<3;i++)assert(host.words[3+i]==d[i]);
    printf("Native original DREAD: %u instructions, 3 matching words\n",n);
    /* A host write goes into X RAM through original ROM DLOAD, not a model command implementation. */
    host.words[3]=0x2345;host.words[4]=0x6789;host.words[5]=0xabcd;
    submit(s,&host,1,0x20,3);n=wait(s,&host,false);
    assert(s->xram[0x20]==0x2345&&s->xram[0x21]==0x6789&&s->xram[0x22]==0xabcd);
    printf("Native original DLOAD: %u instructions, 3 matching RAM words\n",n);
    s->mcu_transfer=mcu_transfer;s->mcu_opaque=&host;host.mcu_word=0x55aa;
    write_data_word(s,&host,0xe591,0xf600);write_data_word(s,&host,0xe592,0);
    write_data_word(s,&host,0xe590,7);
    assert(read_data_word(s,&host,0xe593)==0x55aa&&!(read_data_word(s,&host,0xe590)&1));
    write_data_word(s,&host,0xe593,0x1234);write_data_word(s,&host,0xe590,3);
    assert(host.mcu_word==0x1234&&!(read_data_word(s,&host,0xe590)&1));
    puts("Original ROM accessed MCU memory through measured XBIU word/byte transfer");
    write_data_word(s,&host,0xe539,0x1000);
    pmb7850_dsp_advance_modules(s,96*5);
    assert(read_data_word(s,&host,0xe539)==0x1000);
    write_data_word(s,&host,0xe538,1);
    pmb7850_dsp_advance_modules(s,96*5);
    assert(read_data_word(s,&host,0xe539)==0x1005);
    write_data_word(s,&host,0xe538,0);
    write_data_word(s,&host,0xe532,2);write_data_word(s,&host,0xe533,4);
    write_data_word(s,&host,0xe530,3);
    pmb7850_dsp_advance_modules(s,384*5);
    assert(read_data_word(s,&host,0xe531)==0);
    write_data_word(s,&host,0xe530,3);
    pmb7850_dsp_advance_modules(s,384*4);
    assert(read_data_word(s,&host,0xe531)==4&&(read_data_word(s,&host,0xe505)&0x60)==0x60);
    puts("Original ROM configured actual measured timer registers and observed clock-driven IRQ flags");
    free(s);free(p);free(d);return 0;
}
