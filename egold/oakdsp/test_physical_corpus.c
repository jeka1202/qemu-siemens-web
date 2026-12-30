/* SPDX-License-Identifier: MIT */
/* Compare this native Oak engine with the actual public C60 captured cases.
 * Test image containers are loaded via the original Mask ROM itself, never
 * reimplemented as helper responses. Only public case numbers, counters
 * and opcode categories are emitted. No proprietary phone fullflash input.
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
/* Expected vectors from physical C60 PMB7850 ACS tests, egold-dev f9381964
 * unit/dsp/acs.c. This tests the actual model's MMIO and external ports. */
static bool validate_acs(PMB7850DSP *s){
    static const uint16_t vectors[24][2][4]={
        {{0x0100,0x0200,0x0010,0x0005},{0x0035,0x001b,0x48d1,0x0040}},
        {{0x0300,0x0100,0x0020,0x0007},{0x01e7,0x0219,0x2347,0x0040}},
        {{0x7ff0,0x0000,0x0100,0x0008},{0x0408,0x01f8,0x8d1c,0x0040}},
        {{0x8000,0x7fff,0x0020,0x0010},{0xfff0,0x7fc0,0x3472,0x0040}},
        {{0x0050,0x0050,0x0001,0x0001},{0x7fff,0x7fff,0xd1cb,0x0040}},
        {{0x0050,0x0050,0x0000,0x0000},{0x0050,0x0050,0x472c,0x0040}},
        {{0xff00,0x0010,0x0008,0xfff0},{0x0048,0x0068,0x1cb1,0x0040}},
        {{0x0010,0xff00,0xfff8,0x0010},{0x0028,0xfff8,0x72c7,0x0040}},
        {{0x4000,0xc000,0x4000,0x4000},{0xff00,0xff00,0xcb1f,0x0040}},
        {{0x1234,0x2345,0x0fed,0x00ab},{0x5098,0x2f68,0x2c7c,0x0040}},
        {{0xedcb,0x1111,0x2222,0xf000},{0x2456,0x5567,0xb1f1,0x0040}},
        {{0x0000,0x0000,0x0100,0x0200},{0x1211,0x1011,0xc7c7,0x0040}},
        {{0x0100,0x0200,0x0010,0x0005},{0x0035,0x000f,0x0035,0x0011}},
        {{0x0300,0x0100,0x0020,0x0007},{0x0203,0x01fd,0x0127,0x0203}},
        {{0x7ff0,0x0000,0x0100,0x0008},{0x0408,0x01f8,0x0408,0x0203}},
        {{0x8000,0x7fff,0x0020,0x0010},{0x000c,0x7fc0,0x7fc0,0x0203}},
        {{0x0050,0x0050,0x0001,0x0001},{0x7ffc,0x7ffe,0x7ffe,0x7ffc}},
        {{0x0050,0x0050,0x0000,0x0000},{0x0050,0x0054,0x7ffe,0x7ffc}},
        {{0xff00,0x0010,0x0008,0xfff0},{0x0048,0x0064,0x7ffe,0x7ffc}},
        {{0x0010,0xff00,0xfff8,0x0010},{0x001c,0x0004,0x7ffe,0x7ffc}},
        {{0x4000,0xc000,0x4000,0x4000},{0x3efc,0xbf04,0x7ffe,0x7ffc}},
        {{0x1234,0x2345,0x0fed,0x00ab},{0x5098,0x2f68,0x7ffe,0x7ffc}},
        {{0xedcb,0x1111,0x2222,0xf000},{0x2456,0x3349,0x7ffe,0x7ffc}},
        {{0x0000,0x0000,0x0100,0x0200},{0x130d,0x0f15,0x7ffe,0x7ffc}},
    };
    for(unsigned mode=0;mode<2;mode++){
        pmb7850_dsp_reset(s);
        OakBus *bus=&s->cpu.bus;
        if(!bus->data_write(s,0xe540,mode?1:3)||
           !bus->data_write(s,0xe548,mode?0x8000:0x1234)||
           !bus->data_write(s,0xe549,mode?0x8000:0x0040)||
           !bus->data_write(s,0xe54a,4)||
           !bus->data_write(s,0xe54b,0x20)||
           !bus->data_write(s,0xe54c,0x10))return false;
        for(unsigned i=mode*12;i<(mode+1)*12;i++){
            for(unsigned p=0;p<4;p++)if(!bus->ext_write(s,p,vectors[i][0][p]))return false;
            for(unsigned p=0;p<4;p++){
                uint16_t v;
                if(!bus->ext_read(s,p,&v)||v!=vectors[i][1][p]){
                    fprintf(stderr,"ACS physical vector %u port %u mismatch\n",i,p);return false;
                }
            }
        }
    }
    puts("PHYSICAL_ACS exact=24 total=24");
    return true;
}

int main(int argc,char **argv) {
    if(argc!=5){fprintf(stderr,"expected PROM DROM image golden\n");return 1;}
    size_t np,nd,ni,ng;
    uint16_t *prom=load(argv[1],&np),*drom=load(argv[2],&nd),*images=load(argv[3],&ni),*gold=load(argv[4],&ng);
    if(!prom||!drom||!images||!gold||np!=0xf000||nd!=0x9000||ng!=CASES*RECORD_WORDS)return 1;
    PMB7850DSP *s=calloc(1,sizeof(*s));if(!s)return 1;
    pmb7850_dsp_init(s,prom,drom,0xa030,NULL,NULL,NULL);
    if(!validate_acs(s))return 1;
    size_t off=0;unsigned done=0,matched=0,completed_shards=0,stopped_shards=0,diff_shards=0;
    unsigned stop_type[5]={0},field_diffs[RECORD_WORDS]={0};
    for(unsigned sh=0;sh<SHARDS;sh++) {
        Host h={0};
        pmb7850_dsp_init(s,prom,drom,0xa030,shared_read,shared_write,&h);
        bool valid=until_wait(s,10000),branch=false;
        uint16_t entry=0;
        while(off+2<=ni) {
            uint16_t command=images[off++],addr=images[off++];
            if(command==2){branch=true;entry=addr;break;}
            if((command!=0&&command!=1)||off>=ni){fprintf(stderr,"invalid public test container\n");return 1;}
            uint16_t count=images[off++];
            if(count>509||off+count>ni){fprintf(stderr,"invalid public test transfer\n");return 1;}
            if(valid)valid=start(s,&h,command,addr,count,images+off)&&until_wait(s,30000);
            off+=count;
        }
        if(!branch){fprintf(stderr,"missing public test branch\n");return 1;}
        if(!valid){printf("Shard %u failed genuine ROM load, pc=%04x class=%s\n",sh,s->cpu.pc,fault_name(s));stopped_shards++;continue;}
        h.shared[DONE_WORD]=0;
        if(!start(s,&h,2,entry,0,NULL)){stopped_shards++;continue;}
        h.capture=true;
        OakResult result=OAK_OK;
        unsigned steps;
        for(steps=0;steps<1000000;steps++){
            if(h.shared[DONE_WORD]==0xa55a)break;
            result=pmb7850_dsp_step(s);
            if(result!=OAK_OK||s->stopped)break;
        }
        unsigned shard_complete=0,shard_match=0;
        for(unsigned row=0;row<SHARD_CASES&&sh*SHARD_CASES+row<CASES;row++){
            bool all=true;
            for(unsigned j=0;j<RECORD_WORDS;j++)all&=h.written[row*RECORD_WORDS+j];
            /* Before the test reaches its explicit done marker, the
             * shared buffer also contains loading/dispatch traffic, so
             * only a finished shard is a complete comparison. */
            if(h.shared[DONE_WORD]!=0xa55a||!all)continue;
            shard_complete++;done++;
            unsigned index=sh*SHARD_CASES+row;
            bool mismatch=false;
            for(unsigned j=0;j<RECORD_WORDS;j++)
                if(h.shared[row*RECORD_WORDS+j]!=gold[index*RECORD_WORDS+j]){
                    if(!mismatch){printf("PHYSICAL_CASE_DIFF %u slots",index);mismatch=true;}
                    printf(" %u:%04x/%04x",j,h.shared[row*RECORD_WORDS+j],gold[index*RECORD_WORDS+j]);field_diffs[j]++;
                }
            if(mismatch)puts("");
            if(!memcmp(h.shared+row*RECORD_WORDS,gold+index*RECORD_WORDS,
                       RECORD_WORDS*sizeof(uint16_t))){shard_match++;matched++;}
        }
        if(h.shared[DONE_WORD]==0xa55a){
            completed_shards++;
            if(shard_match!=shard_complete)diff_shards++;
            printf("Shard %u complete: %u/%u exact captured records\n",sh,shard_match,shard_complete);
        }else{
            stopped_shards++;
            if(result<=OAK_MEMORY_FAULT)stop_type[result]++;
            printf("Shard %u stop: pc=%04x class=%s result=%u\n",sh,s->cpu.pc,fault_name(s),(unsigned)result);
        }
    }
    if(off!=ni){fprintf(stderr,"unconsumed public test input\n");return 1;}
    printf("PHYSICAL_CORPUS total=%u complete=%u exact=%u shards_done=%u shards_stopped=%u diff_shards=%u\n",CASES,done,matched,completed_shards,stopped_shards,diff_shards);
    printf("PHYSICAL_FIELD_MISMATCHES");
    for(unsigned j=0;j<RECORD_WORDS;j++)printf(" %u:%u",j,field_diffs[j]);
    puts("");
    /* Exploratory audit, not an all-instructions acceptance claim. */
    free(s);free(prom);free(drom);free(images);free(gold);return 0;
}
