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
    if(a>1){s->pram[a]=v;s->program_writes++;} /* immutable vector ignores writes, as measured */
    return true;
}
/* ACS is measured on PMB7850 A030. The port write path aliases IN0-3;
 * ext1 reads commit the step. Physical case665 reads ext3=0 outside
 * enabled ACS; output latches remain visible, disabled ext0/1 unknown. */
static int32_t acs_signed(uint16_t v){return (v&0x8000)?(int32_t)v-65536:v;}
static uint16_t acs_max(uint16_t a,uint16_t b){return acs_signed(a)>=acs_signed(b)?a:b;}
static bool ext_write(void *opaque,uint16_t port,uint16_t v){
    PMB7850DSP *s=opaque;
    if(port>3)return false;
    s->acs_in[port]=v;
    if(port==2&&(s->acs_ctrl&2))s->acs_metric_b=v;
    return true;
}
static bool ext_read(void *opaque,uint16_t port,uint16_t *v){
    PMB7850DSP *s=opaque;
    if(port>3)return false;
    if(port>=2){*v=s->acs_out[port-2];return true;}
    if(!(s->acs_ctrl&1))return false;
    uint16_t a0=(uint16_t)(s->acs_path[0]+s->acs_in[2]+s->acs_in[3]);
    uint16_t b0=(uint16_t)(s->acs_path[1]-s->acs_metric_b+s->acs_in[3]);
    uint16_t a1=(uint16_t)(s->acs_path[0]-s->acs_in[2]-s->acs_in[3]);
    uint16_t b1=(uint16_t)(s->acs_path[1]+s->acs_metric_b-s->acs_in[3]);
    if(port==0){*v=acs_max(a0,b0);return true;}
    *v=acs_max(a1,b1);
    if(s->acs_ctrl&2){
        unsigned b0_wins=acs_signed(b0)>acs_signed(a0),b1_wins=acs_signed(b1)>acs_signed(a1);
        s->acs_out[0]=(uint16_t)((s->acs_out[0]<<2)|(b0_wins<<1)|b1_wins);
    }else{
        s->acs_out[0]=acs_max(s->acs_out[0],acs_max(a0,a1));
        s->acs_out[1]=acs_max(s->acs_out[1],acs_max(b0,b1));
    }
    s->acs_path[0]=s->acs_in[0];s->acs_path[1]=s->acs_in[1];
    return true;
}
static bool peripheral_read(PMB7850DSP *s,uint16_t a,uint16_t *v) {
    if(a>=0xe200&&a<0xe400)*v=s->mod_ram[a-0xe200];
    else if(a>=0xe400&&a<0xe440)*v=s->cipher_ram[a-0xe400];
    else if(a>=0xe520&&a<0xe528)*v=s->ciph_regs[a-0xe520];
    else if(a==0xe530)*v=s->tmr1_ctrl;
    else if(a==0xe531)*v=s->tmr1_cnt;
    else if(a>=0xe532&&a<=0xe533)*v=s->tmr1_int[a-0xe532];
    else if(a==0xe538)*v=s->tmr2_ctrl;
    else if(a==0xe539)*v=s->tmr2_cnt;
    else if(a==0xe53a)*v=s->tmr2_max;
    else if(a==0xe540)*v=s->acs_ctrl;
    else if(a==0xe54a)*v=s->acs_metric_b;
    else if(a>=0xe54b&&a<=0xe54c)*v=s->acs_path[a-0xe54b];
    else if(a>=0xe550&&a<0xe558)*v=s->mod_regs[a-0xe550];
    else if(a>=0xe560&&a<=0xe561) {
        unsigned n=a-0xe560;*v=s->i2s_wr[n]|((uint16_t)s->i2s_rd[n]<<5);
    } else if(a==0xe562)*v=s->i2s_ctrl;
    else if(a>=0xe570&&a<0xe573)*v=s->afe_regs[a-0xe570];
    else if(a>=0xe581&&a<0xe58d)*v=s->bb_regs[a-0xe581];
    else if(a==0xe590)*v=s->xbiu_ctrl;
    else if(a==0xe591)*v=s->xbiu_low;
    else if(a==0xe592)*v=s->xbiu_high;
    else if(a==0xe593)*v=s->xbiu_data;
    else return false;
    return true;
}
static bool peripheral_write(PMB7850DSP *s,uint16_t a,uint16_t v) {
    if(a>=0xe200&&a<0xe400)s->mod_ram[a-0xe200]=v;
    else if(a>=0xe400&&a<0xe440)s->cipher_ram[a-0xe400]=v;
    else if(a>=0xe520&&a<0xe528) {
        /* Configured cipher registers are real latches; no invented active
         * cipher operation/result until the actual unit is implemented. */
        if(a==0xe520){if(v&1)return false;s->ciph_regs[0]=v&2;}
        else s->ciph_regs[a-0xe520]=v;
    } else if(a==0xe530) {
        bool enabled=s->tmr1_ctrl&1;
        if(!(v&1)){s->tmr1_ctrl=0;}
        else {
            s->tmr1_ctrl=(s->tmr1_ctrl&4)|1;
            if(enabled&&(v&2)){s->tmr1_cnt=0;s->timer1_phase=0;s->tmr1_ctrl=5;}
        }
    } else if(a>=0xe532&&a<=0xe533)s->tmr1_int[a-0xe532]=v&0xfff;
    else if(a==0xe538){s->tmr2_ctrl=v&1;}
    else if(a==0xe539)s->tmr2_cnt=v;
    else if(a==0xe53a)s->tmr2_max=v;
    else if(a==0xe540)s->acs_ctrl=v&3;
    else if(a>=0xe541&&a<=0xe544)s->acs_in[a-0xe541]=v;
    else if(a>=0xe548&&a<=0xe549)s->acs_out[a-0xe548]=v;
    else if(a==0xe54a)s->acs_metric_b=v;
    else if(a>=0xe54b&&a<=0xe54c)s->acs_path[a-0xe54b]=v;
    else if(a>=0xe550&&a<0xe558) {
        static const uint16_t masks[]={0x101,0,0x1ff,0x7ff,0x7ff,0x7f,0x7f,0xfff};
        unsigned n=a-0xe550;
        if(n==1)return true; /* measured read-only status */
        s->mod_regs[n]=v&masks[n];
        if(!n)s->mod_regs[1]=((v&0x100)||s->mod_tx)?1:0;
    } else if(a>=0xe560&&a<=0xe561) {
        unsigned n=a-0xe560;s->i2s_samples[n][s->i2s_wr[n]]=v;
        s->i2s_wr[n]=(s->i2s_wr[n]+1)&31;
    } else if(a==0xe562)s->i2s_ctrl=v&0xfff;
    else if(a==0xe570)s->afe_regs[0]=v;
    else if(a==0xe572)s->afe_regs[2]=v&15;
    else if(a>=0xe581&&a<0xe58d) {
        unsigned n=a-0xe581;
        if(n==0){s->bb_enable=!!(v&1);if(!s->bb_enable){s->bb_active=false;s->bb_regs[0]&=~1;}}
        else if(n>=2)s->bb_regs[n]=v&0x3fff;
        /* No RF or TPU window input is invented. */
    } else if(a==0xe591)s->xbiu_low=v;
    else if(a==0xe592)s->xbiu_high=v&255;
    else if(a==0xe593)s->xbiu_data=v;
    else if(a==0xe590) {
        uint16_t ctrl=v&7;
        if(ctrl&1){
            uint32_t address=((uint32_t)s->xbiu_high<<16)|s->xbiu_low;
            unsigned instruction=(ctrl>>1)&3;
            uint16_t data=s->xbiu_data;
            if(!instruction||!s->mcu_transfer||
               !s->mcu_transfer(s->mcu_opaque,address,instruction,&data))return false;
            s->xbiu_data=data;
            ctrl&=~1; /* actual callback succeeded, no fabricated acknowledgement */
        }
        s->xbiu_ctrl=ctrl;
    } else return false;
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
    else return peripheral_read(s,a,v);
    return true;
}
static bool data_write(void *opaque,uint16_t a,uint16_t v) {
    PMB7850DSP *s=opaque;
    if(a<PMB7850_XRAM_WORDS)s->xram[a]=v;
    else if(a>=0xe000&&a<0xe200){
        bool ok=s->shared_write&&s->shared_write(s->shared_opaque,a-0xe000,v);
        if(ok)s->shared_writes++;return ok;
    }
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
    else return peripheral_write(s,a,v);
    return true;
}
void pmb7850_dsp_reset(PMB7850DSP *s) {
    OakBus bus={s,program_read,data_read,program_write,data_write,ext_read,ext_write};
    oak_init(&s->cpu,&bus);
    /* All 915 physical C60 captured records show ST2 bit12 read as 1. */
    s->cpu.st2_fixed=0x1000;s->cpu.st2=0x1000;
    /* The measured 915 records also all retain ST1 reserved bits 8/9. */
    s->cpu.st1_fixed=0x0300;s->cpu.st1=0x0300;
    /* Physical C60 cases 648/649 read reserved ICR high bits as 0xff. */
    s->cpu.icr_fixed=0xff00;
    s->flags=0;s->debug=0;s->tomcu=0;s->stopped=false;
    s->instructions=s->pram_instructions=s->program_writes=s->shared_writes=s->host_pulses=s->irq_entries=0;
    memset(s->sem_owner,0,sizeof(s->sem_owner));
    memset(s->sem_wait,0,sizeof(s->sem_wait));
    memset(s->irq_flags,0,sizeof(s->irq_flags));
    memset(s->irq_enable,0,sizeof(s->irq_enable));
    s->tmr1_ctrl=s->tmr1_cnt=0;s->tmr1_int[0]=s->tmr1_int[1]=0xfff;
    s->tmr2_ctrl=s->tmr2_cnt=0;s->tmr2_max=0xffff;
    s->timer1_phase=s->timer2_phase=0;
    s->acs_ctrl=s->acs_metric_b=0;
    memset(s->acs_in,0,sizeof(s->acs_in));memset(s->acs_out,0,sizeof(s->acs_out));memset(s->acs_path,0,sizeof(s->acs_path));
    s->xbiu_ctrl=s->xbiu_low=s->xbiu_high=s->xbiu_data=0;
    memset(s->mod_regs,0,sizeof(s->mod_regs));s->mod_regs[5]=s->mod_regs[6]=0x7f;
    memset(s->bb_regs,0,sizeof(s->bb_regs));memset(s->ciph_regs,0,sizeof(s->ciph_regs));
    s->mod_phase=s->mod_position=0;s->mod_tx=false;
    s->bb_phase=0;s->bb_window=0;s->bb_enable=s->bb_active=false;
    /* Cold memory initialized on creation; reset does not clear RAM. */
}
void pmb7850_dsp_init(PMB7850DSP *s,const uint16_t *p,const uint16_t *d,uint16_t hw,
                     OakRead read,OakWrite write,void *opaque) {
    memset(s,0,sizeof(*s));s->prom=p;s->drom=d;s->hardware_id=hw;
    s->shared_read=read;s->shared_write=write;s->shared_opaque=opaque;
    s->i2s_ctrl=0x0800; /* physical cold reset; DSP reset retains FIFO/control */
    pmb7850_dsp_reset(s);
}
void pmb7850_dsp_mcu_set_flags(PMB7850DSP *s,uint16_t v){s->flags|=v;}
void pmb7850_dsp_mcu_clear_flags(PMB7850DSP *s,uint16_t v){s->flags&=~v;}
void pmb7850_dsp_mcu_pulse(PMB7850DSP *s,unsigned line) {
    if(line<3)s->irq_flags[0]|=1u<<line;
    else if(line==3)s->irq_flags[1]|=1;
    if(line<4){s->stopped=false;s->host_pulses++;}
}
OakResult pmb7850_dsp_step(PMB7850DSP *s){
    unsigned inputs=0;bool accepted;
    for(unsigned n=0;n<3;n++)if(s->irq_flags[n]&s->irq_enable[n])inputs|=1u<<n;
    OakResult r=oak_accept_irq(&s->cpu,inputs,&accepted);
    if(r!=OAK_OK)return r;
    if(accepted){s->irq_entries++;return OAK_OK;}
    bool pram=s->cpu.pc<0x1000;
    r=oak_step(&s->cpu);
    if(r==OAK_OK){s->instructions++;if(pram)s->pram_instructions++;}
    return r;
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

/* GSM timer event codes from physical C60 baseband.c and tpu-events.h.
 * No live RF is emitted; a disconnected receiver has explicit zero I/Q input. */
void pmb7850_dsp_tpu_event(PMB7850DSP *s,unsigned code,bool receiver){
    static const uint8_t status[]={0,2,8,16,4,8};
    static const uint8_t start_bits[]={0,6,8,9,7,0};
    static const uint8_t buf_start[]={0,2,8,10,5,8};
    if(code>=1&&code<=5){
        s->bb_window=code;
        s->bb_active=s->bb_enable&&receiver&&(s->clock_requests&2);
        s->bb_regs[0]=status[code]|s->bb_active;
        if(start_bits[code])s->irq_flags[0]|=1u<<start_bits[code];
        if(s->bb_active){s->bb_regs[1]=s->bb_regs[buf_start[code]];s->bb_phase=0;}
    }else if(code==6){
        unsigned old=s->bb_window;
        if(old==1)s->irq_flags[0]|=1u<<11;
        else if(old==4)s->irq_flags[0]|=1u<<12;
        if(s->bb_active){
            if(old==1)s->irq_flags[2]|=1u<<4;
            else if(old==4)s->irq_flags[2]|=1u<<5;
            else if(old==2)s->irq_flags[2]|=1u<<13;
            else if(old==5)s->irq_flags[2]|=1u<<14;
        }
        s->bb_window=0;s->bb_active=false;s->bb_regs[0]=0;
    }else if(code==7||code==8){
        s->mod_tx=code==7;s->mod_regs[1]=s->mod_tx||!!(s->mod_regs[0]&0x100);
        s->irq_flags[0]|=1u<<(code==7?5:10);
    }else if(code==14||code==15)s->irq_flags[1]|=1u<<(code==14?4:9);
}
/* Clocked state derived from measured module dividers. No RF or speech
 * input is generated here; caller provides elapsed module clocks. */
void pmb7850_dsp_advance_modules(PMB7850DSP *s,uint64_t clocks) {
    if(s->tmr1_ctrl&4) {
        uint64_t ticks=(clocks+s->timer1_phase)/384;
        s->timer1_phase=(uint32_t)((clocks+s->timer1_phase)%384);
        while(ticks--&&(s->tmr1_ctrl&4)){
            if(s->tmr1_cnt<0xfff)s->tmr1_cnt++;
            for(unsigned n=0;n<2;n++)if(s->tmr1_cnt==s->tmr1_int[n])s->irq_flags[1]|=1u<<(5+n);
            if(s->tmr1_cnt==0xfff)s->tmr1_ctrl&=~4;
        }
    }
    if(s->tmr2_ctrl&1) {
        uint64_t ticks=(clocks+s->timer2_phase)/96;
        s->timer2_phase=(uint32_t)((clocks+s->timer2_phase)%96);
        while(ticks--){
            if(s->tmr2_cnt>=s->tmr2_max){s->tmr2_cnt=0;s->irq_flags[1]|=0x80;}
            else s->tmr2_cnt++;
        }
    }
    if(s->mod_regs[1]&1) {
        uint64_t ticks=(clocks+s->mod_phase)/384;
        s->mod_phase=(uint32_t)((clocks+s->mod_phase)%384);
        while(ticks--){
            s->mod_position=(s->mod_position+1)&511;
            if(s->mod_position==s->mod_regs[2])s->irq_flags[1]|=8;
        }
    }
    if((s->i2s_ctrl&3)==3) {
        unsigned rate=(s->i2s_ctrl>>4)&3;
        if(rate<3) {
            uint32_t period=3264u<<rate;
            uint64_t ticks=(clocks+s->i2s_phase)/period;
            s->i2s_phase=(uint32_t)((clocks+s->i2s_phase)%period);
            unsigned level=((s->i2s_ctrl>>8)&15)*2;
            while(ticks--){
                for(unsigned n=0;n<2;n++)s->i2s_rd[n]=(s->i2s_rd[n]+1)&31;
                if(((s->i2s_wr[0]-s->i2s_rd[0])&31)==level&&
                   ((s->i2s_wr[1]-s->i2s_rd[1])&31)==level)s->irq_flags[0]|=0x4000;
            }
        }
    }
    if(s->bb_active&&(s->clock_requests&2)&&s->bb_window>=1&&s->bb_window<=5){
        static const uint8_t start[]={0,2,8,10,5,8},end[]={0,4,9,11,7,9};
        unsigned w=s->bb_window;
        uint64_t elapsed=clocks+s->bb_phase,ticks=elapsed/384;
        s->bb_phase=elapsed%384;
        while(ticks--&&s->bb_active){
            uint16_t p=s->bb_regs[1],first=s->bb_regs[start[w]],last=s->bb_regs[end[w]];
            if(first>=last||last>PMB7850_XRAM_WORDS||p<first||p>=last){
                s->bb_active=false;s->bb_regs[0]&=~1;break;
            }
            for(unsigned i=0;i<2&&s->bb_active;i++){
                s->xram[p++]=0; /* explicitly disconnected analog input */
                if(w==1&&p==s->bb_regs[3])s->irq_flags[2]|=1;
                if(w==4&&p==s->bb_regs[6])s->irq_flags[2]|=2;
                if(p==last){
                    if(w==3){s->bb_active=false;s->bb_regs[0]&=~1;s->irq_flags[2]|=1u<<3;}
                    else p=first;
                }
            }
            s->bb_regs[1]=p;
        }
    }
    if((s->clock_requests&1)&&!(s->afe_regs[2]&1)) {
        uint64_t total=clocks+s->afe_phase;
        s->afe_phase=(uint32_t)(total%13056);
        if(total>=13056)s->irq_flags[1]|=2;
        /* Input register remains explicit silence unless a future analog
         * source supplies samples; no actual GSM stream is fabricated. */
    }
}
