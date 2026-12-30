/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Opt-in TPU timing/RAM subset, physical PMB7850 C60 measurements:
 * egold-dev f9381964 unit/dsp/tpu-events.c, tpu-events.h and generated regs.
 * No RF samples, radio events or unmeasured register behavior synthesized. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/ifx16/mod.h"
#include "hw/core/qdev-properties.h"

#define TYPE_PMB7850_TPU "pmb7850-tpu"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Tpu, PMB7850_TPU)
enum { TOVF=0x22,TCLT=0x34,TEAPB=0x40,TEAPT=0x42,
       TGERT=0x46,TGERB=0x48,TPARA=0x60,TRAM=0x400 };
struct Pmb7850Tpu {
    Ifx16Module parent_obj;
    bool measured;
    uint16_t ovf,base,top,gert,gerb,para,counter;
    uint16_t ram[512];
    int64_t start_ns;
    uint64_t counts[6];
};
static const DebugReg tpu_reg[]={
    {"TOVF",TOVF,NULL,0},{"TCLT",TCLT,NULL,0},
    {"TEAPB",TEAPB,NULL,0},{"TEAPT",TEAPT,NULL,0},{"TGERT",TGERT,NULL,0},
    {"TGERB",TGERB,NULL,0},{"TPARA",TPARA,NULL,0},{"RAM",TRAM,NULL,0}
};
static const DebugRegs tpu_regs={
    .regs=tpu_reg,.count=ARRAY_SIZE(tpu_reg),.reg_size=2,.addr_digits=4,
};
static Ifx16Window tpu_window(uint32_t o){
    if(o==TRAM)return (Ifx16Window){g_strdup("pmb7850-tpu.ram"),0x400};
    return (Ifx16Window){g_strdup_printf("pmb7850-tpu.%04x",o),2};
}
static uint16_t tpu_count(Pmb7850Tpu *s,int64_t now){
    if(!(s->para&1)||now<=s->start_ns)return s->counter;
    /* Physical reset oscillator 26MHz / 6, rational conversion avoids
     * accumulated rounding error. A 15-bit configured overflow wraps. */
    uint64_t ns=now-s->start_ns;
    uint64_t ticks=(ns/3000)*13+(ns%3000)*13/3000;
    return (s->counter+ticks)%((uint32_t)s->ovf+1);
}
static void tpu_observe(Pmb7850Tpu *s,uint32_t o,bool write){
    unsigned group=o==TCLT?0:o>=TRAM?2:1;
    unsigned k=group+(write?3:0);
    uint64_t n=++s->counts[k];
    if(n<=4||(n&(n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-tpu: ns=%" PRId64 " group=%u write=%u count=%" PRIu64 "\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,write,n);
}
static uint32_t tpu_read(Ifx16Module *m,uint32_t o){
    Pmb7850Tpu *s=PMB7850_TPU(m);
    if(!s->measured)return 0;
    tpu_observe(s,o,false);
    if(o>=TRAM&&o<TRAM+0x400)return s->ram[(o-TRAM)/2];
    switch(o){
    case TOVF:return s->ovf;case TCLT:return tpu_count(s,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
    case TEAPB:return s->base;case TEAPT:return s->top;case TGERT:return s->gert;
    case TGERB:return s->gerb;case TPARA:return s->para;default:return 0;
    }
}
static void tpu_write(Ifx16Module *m,uint32_t o,uint32_t v){
    Pmb7850Tpu *s=PMB7850_TPU(m);
    if(!s->measured)return;
    tpu_observe(s,o,true);
    if(o>=TRAM&&o<TRAM+0x400){s->ram[(o-TRAM)/2]=v;return;}
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    switch(o){
    case TOVF:s->counter=tpu_count(s,now);s->start_ns=now;s->ovf=v&0x7fff;s->counter%=s->ovf+1;break;
    case TEAPB:s->base=v&0x1ff;break;case TEAPT:s->top=v&0x1ff;break;
    case TGERT:s->gert=v;break;case TGERB:s->gerb=v;break;
    case TPARA:
        if(!(s->para&1)&&(v&1)){s->counter=0;s->start_ns=now;}
        else if((s->para&1)&&!(v&1)){s->counter=tpu_count(s,now);s->start_ns=now;}
        s->para=v&3;break;
    default:break;
    }
}
static void tpu_reset(Object *obj,ResetType type){
    Pmb7850Tpu *s=PMB7850_TPU(obj);
    s->ovf=0x7fff;s->base=s->top=s->gert=s->gerb=s->para=s->counter=0;
    s->start_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    memset(s->ram,0,sizeof(s->ram));memset(s->counts,0,sizeof(s->counts));
}
static const Property tpu_props[]={
    DEFINE_PROP_BOOL("egold-measured",Pmb7850Tpu,measured,false),
};
static void tpu_class_init(ObjectClass *oc,const void *unused){
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&tpu_regs;mc->get_window=tpu_window;mc->read=tpu_read;mc->write=tpu_write;
    device_class_set_props(DEVICE_CLASS(oc),tpu_props);
    RESETTABLE_CLASS(oc)->phases.hold=tpu_reset;
}
static const TypeInfo tpu_type={
    .name=TYPE_PMB7850_TPU,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Tpu),.class_init=tpu_class_init,
};
static void tpu_register_types(void){type_register_static(&tpu_type);}
type_init(tpu_register_types)
