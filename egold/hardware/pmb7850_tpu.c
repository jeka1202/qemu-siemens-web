/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental E-Gold PMB7850 RTDMA timing subset.
 * Original C60 FW27 IRQ64/65 handlers 876A46/876B1A read E034 and
 * compare registers E024/E026. Native traces 52269617867, 52270113244
 * show the actual initialization: E022=270f, E024=0, E026=2328,
 * E048=20, E046=0, E060=3. No firmware flags/PC are modified.
 *
 * The related upstream PMB887x TPU (hw/ifx/tpu/tpu.c) uses a 13 MHz
 * input divided by six, 10000 ticks per regular GSM frame. Apply
 * that clock to this 16-bit E-Gold register map. E060 bit 0/1 gating
 * is an explicitly experimental interpretation of the observed 0->3
 * control sequence, not a silicon measurement. E048 bit 0 is the
 * timer-initialization command (egold-dev PMB7850 register map).
 * Measured opt-in PMB7850 C60 subset (egold-dev f9381964): 26 MHz/6
 * clock, TEAPB/TEAPT 9-bit fields and 512-word timer RAM. Keep former
 * experimental MCU compare IRQ behavior; no fabricated RF/DSP events.
 */
#include "qemu/osdep.h"
#include "hw/core/irq.h"
#include "hw/core/qdev-properties.h"
#include "hw/ifx16/mod.h"
#include "qemu/timer.h"
#include "qemu/bitops.h"
#include "qemu/log.h"

#define TYPE_PMB7850_TPU "pmb7850-tpu"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Tpu, PMB7850_TPU)
enum {
    TPU_CORRECTION=0x20, TPU_OVERFLOW=0x22, TPU_INT0=0x24,
    TPU_INT1=0x26, TPU_SKIP=0x30, TPU_COUNTER=0x34,
    TPU_TEAPB=0x40, TPU_TEAPT=0x42,
    TPU_TGERT=0x46, TPU_TPARA=0x48, TPU_CTRL=0x60, TPU_RFRAM=0x80, TPU_RAM=0x400
};
struct Pmb7850Tpu {
    Ifx16Module parent_obj;
    QEMUTimer *timer;
    qemu_irq irq[2];
    uint16_t correction, overflow, compare[2], skip, tgert, tpara, control;
    uint32_t count, fraction;
    int64_t last_ns;
    bool correction_pending,measured;
    uint16_t event_base,event_top,ram[512];
    uint64_t counts[6],events;
    /* Public PMB7850 RFRAM window E080..E3ff, 448 words. */
    bool rf_ram_enabled,tgerb_no_counter_reset,gp2_code11_candidate,compare1_fdis_candidate;
    uint16_t rf_ram[0x380/2];
    bool rf_written[0x380/2];
    uint64_t rf_counts[3],event_outcome[7],event_detail[48];
    Object *mailbox,*scu,*itc;
    qemu_irq gp2_irq;
    uint16_t event_cursor,event_time,event_trigger,event_first_word,event_time_raw;
    bool event_valid,advancing;
};
static const DebugReg reg[] = {
    {"CORRECTION",TPU_CORRECTION,NULL,0},{"OVERFLOW",TPU_OVERFLOW,NULL,0},
    {"INT0",TPU_INT0,NULL,0},{"INT1",TPU_INT1,NULL,0},{"SKIP",TPU_SKIP,NULL,0},
    {"COUNTER",TPU_COUNTER,NULL,0},{"TEAPB",TPU_TEAPB,NULL,0},{"TEAPT",TPU_TEAPT,NULL,0},
    {"TGERT",TPU_TGERT,NULL,0},
    {"TPARA",TPU_TPARA,NULL,0},{"CONTROL",TPU_CTRL,NULL,0},{"RFRAM",TPU_RFRAM,NULL,0},{"RAM",TPU_RAM,NULL,0}
};
static const DebugRegs regs={.regs=reg,.count=ARRAY_SIZE(reg),.reg_size=2,.addr_digits=4};

static Ifx16Window tpu_window(uint32_t o){
    if(o==TPU_RFRAM)return (Ifx16Window){g_strdup("pmb7850-tpu.rfram"),0x380};
    if(o==TPU_RAM)return (Ifx16Window){g_strdup("pmb7850-tpu.ram"),0x400};
    return (Ifx16Window){g_strdup_printf("pmb7850-tpu.%04x",o),2};
}
static unsigned rate(Pmb7850Tpu *s){return s->measured?26:13;}
static void tpu_observe(Pmb7850Tpu *s,uint32_t o,bool write){
    if(!s->measured)return;
    unsigned group=o==TPU_COUNTER?0:o>=TPU_RAM?2:1;
    unsigned k=group+(write?3:0);
    uint64_t n=++s->counts[k];
    if(n<=4||(n&(n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-tpu: ns=%" PRId64 " group=%u write=%u count=%" PRIu64 "\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,write,n);
}
#include "../mailbox/pmb7850_oak_bridge.h"
unsigned c166_scu_gp2_route(Object *obj);
bool c166_itc_tpu_compare1_enabled(Object *obj);
void pmb7850_tpu_set_itc(Object *obj,Object *itc){PMB7850_TPU(obj)->itc=itc;}
void pmb7850_tpu_set_scu(Object *obj,Object *scu){PMB7850_TPU(obj)->scu=scu;}
void pmb7850_tpu_set_mailbox(Object *obj,Object *mailbox){
    PMB7850_TPU(obj)->mailbox=mailbox;
}
static void tpu_rf_observe(Pmb7850Tpu *s,unsigned cat){
    if(g_strcmp0(g_getenv("EGOLD_TPU_RF_OBSERVE"),"1")!=0)return;
    uint64_t n=++s->rf_counts[cat];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-tpu-rfram ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
static void tpu_event_outcome(Pmb7850Tpu *s,unsigned cat){
    if(g_strcmp0(g_getenv("EGOLD_TPU_RF_OBSERVE"),"1")!=0)return;
    uint64_t n=++s->event_outcome[cat];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-tpu-event-outcome ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
static void tpu_event_detail(Pmb7850Tpu *s,unsigned cat){
    if(g_strcmp0(g_getenv("EGOLD_TPU_RF_OBSERVE"),"1")!=0)return;
    uint64_t n=++s->event_detail[cat];
    if((n&(n-1))==0)qemu_log_mask(LOG_GUEST_ERROR,
        "egold-tpu-event-detail ns=%" PRId64 " category=%u count=%" PRIu64 "\n",
        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),cat,n);
}
static void prefetch(Pmb7850Tpu *s){
    unsigned i=s->event_cursor;
    s->event_valid=s->measured&&i+2u<s->event_top&&i+2u<512;
    if(s->event_valid){s->event_first_word=s->ram[i];s->event_time_raw=s->ram[i+1];s->event_time=s->event_time_raw&0x7fff;s->event_trigger=s->ram[i+2];s->event_cursor=i+3;}
}
static void event_begin_frame(Pmb7850Tpu *s){
    s->event_cursor=s->event_base;
    prefetch(s);
}
static void event_due(Pmb7850Tpu *s){
    /* A bounded table of three-word entries. Ignore stale/past or unknown
     * events; only measured code categories are forwarded. */
    for(unsigned n=0;n<171&&s->event_valid&&s->event_time<=s->count;n++){
        uint16_t time=s->event_time,trigger=s->event_trigger;
        uint16_t first=s->event_first_word,raw_time=s->event_time_raw;
        prefetch(s);
        if(time==s->count){
            unsigned code=(trigger>>6)&31;
            /* Count fixed event decoder classes and presence of other fields only. */
            tpu_event_detail(s,code);
            if(first)tpu_event_detail(s,32);
            if(trigger&0x3f)tpu_event_detail(s,33);
            if(raw_time&0x8000)tpu_event_detail(s,34);
            if(trigger&0xf000)tpu_event_detail(s,35);
            /* Hypothesis only: the sole remaining decoder class 11 may
             * drive the documented PMB7850 TPU INT_GP2 input of SCU EXI6.
             * Never inject an interrupt without the normal enabled B route. */
            if(code==11&&s->scu){
                unsigned route=c166_scu_gp2_route(s->scu);
                tpu_event_detail(s,36+route);
                if(s->gp2_code11_candidate&&route==1){
                    tpu_event_detail(s,39);qemu_irq_pulse(s->gp2_irq);
                }
            }
            if((code>=1&&code<=8)||code==14||code==15){
                tpu_event_outcome(s,0);
                uint64_t count=++s->events;
                if(count<=4||(count&(count-1))==0)
                    qemu_log_mask(LOG_GUEST_ERROR,"egold-tpu: ns=%" PRId64 " group=3 write=1 count=%" PRIu64 "\n",
                        qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),count);
                if(s->mailbox)pmb7850_mailbox_tpu_event(s->mailbox,code,!!(trigger&0x800));
            }else if(code==0)tpu_event_outcome(s,(trigger&0x800)?4:3);
            else tpu_event_outcome(s,1);
        }else tpu_event_outcome(s,2);
    }
}
static bool running(Pmb7850Tpu *s) {
    return (s->control & (s->measured?1:3)) != 0 && s->overflow >= 1;
}
static bool compare1_guest_enabled(Pmb7850Tpu *s){return s->itc&&c166_itc_tpu_compare1_enabled(s->itc);}
static bool compare_gate(Pmb7850Tpu *s,unsigned i){
    return (s->control&BIT(i)) || (i==1&&s->measured&&s->compare1_fdis_candidate&&(s->control&1));
}
static void fire(Pmb7850Tpu *s,unsigned i) {
    bool old_enabled=(s->control&BIT(i))!=0;
    if(s->measured&&i==1){
        bool guest_enabled=compare1_guest_enabled(s);
        tpu_event_detail(s,old_enabled?40:guest_enabled?41:42);
        if(!old_enabled && s->compare1_fdis_candidate && guest_enabled){
            tpu_event_detail(s,43);qemu_irq_pulse(s->irq[1]);return;
        }
    }
    if(old_enabled)qemu_irq_pulse(s->irq[i]);
}

/* Counter elapsed ticks at exactly 13/6000 ticks/ns, retaining the
 * fractional remainder; scheduling uses ceiling rather than truncating. */
static void advance(Pmb7850Tpu *s) {
    if(s->advancing)return;
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    uint64_t delta=MAX(now-s->last_ns,0);
    s->last_ns=now;
    if (!running(s)) return;
    s->advancing=true;
    event_due(s);
    uint64_t accumulated=delta*rate(s)+s->fraction;
    uint64_t ticks=accumulated/6000;
    s->fraction=accumulated%6000;
    while(ticks) {
        uint32_t period=(uint32_t)s->overflow+1;
        uint32_t until=period-s->count;
        if(s->event_valid&&s->event_time>s->count&&s->event_time<period)until=MIN(until,s->event_time-s->count);
        uint32_t step=MIN(ticks,until);
        uint32_t end=s->count+step;
        for(unsigned i=0;i<2;i++)
            if(s->compare[i]>s->count && s->compare[i]<period &&
               s->compare[i]<=end) fire(s,i);
        ticks-=step;
        s->count=end;
        if(s->count==period) {
            s->count=0;
            if(s->correction_pending) {
                s->overflow=MAX(s->correction&0x7fff,1);
                s->correction_pending=false;
            }
            for(unsigned i=0;i<2;i++)if(s->compare[i]==0)fire(s,i);
            event_begin_frame(s);
        }
        event_due(s);
    }
    s->advancing=false;
}
static void schedule(Pmb7850Tpu *s) {
    timer_del(s->timer);
    if(!running(s))return;
    uint32_t period=(uint32_t)s->overflow+1;
    uint32_t next=period-s->count;
    if(s->event_valid&&s->event_time>s->count&&s->event_time<period)next=MIN(next,s->event_time-s->count);
    for(unsigned i=0;i<2;i++) {
        if(compare_gate(s,i) && s->compare[i]>s->count &&
           s->compare[i]<period)
            next=MIN(next,s->compare[i]-s->count);
    }
    uint64_t ns=((uint64_t)next*6000-s->fraction+rate(s)-1)/rate(s);
    timer_mod(s->timer,s->last_ns+MAX(ns,1));
}
static void callback(void *opaque) {
    Pmb7850Tpu *s=opaque;advance(s);schedule(s);
}
static uint32_t tpu_read(Ifx16Module *m,uint32_t offset) {
    Pmb7850Tpu *s=PMB7850_TPU(m);advance(s);schedule(s);
    if(offset>=TPU_RFRAM&&offset<TPU_RAM){
        unsigned i=(offset-TPU_RFRAM)/2;
        tpu_rf_observe(s,s->rf_written[i]?2:1);
        return s->measured&&s->rf_ram_enabled?s->rf_ram[i]:0;
    }
    tpu_observe(s,offset,false);
    if(offset>=TPU_RAM&&offset<TPU_RAM+0x400)return s->measured?s->ram[(offset-TPU_RAM)/2]:0;
    switch(offset) {
    case TPU_CORRECTION:return s->correction;
    case TPU_OVERFLOW:return s->overflow;
    case TPU_INT0:return s->compare[0];
    case TPU_INT1:return s->compare[1];
    case TPU_SKIP:return s->skip;
    case TPU_COUNTER:return s->count;
    case TPU_TEAPB:return s->measured?s->event_base:0;
    case TPU_TEAPT:return s->measured?s->event_top:0;
    case TPU_TGERT:return s->tgert;
    case TPU_TPARA:return s->tpara;
    case TPU_CTRL:return s->control;
    default:return 0;
    }
}
static void tpu_write(Ifx16Module *m,uint32_t offset,uint32_t value) {
    Pmb7850Tpu *s=PMB7850_TPU(m);advance(s);
    if(offset>=TPU_RFRAM&&offset<TPU_RAM){
        unsigned i=(offset-TPU_RFRAM)/2;
        tpu_rf_observe(s,0);s->rf_written[i]=true;
        if(s->measured&&s->rf_ram_enabled)s->rf_ram[i]=(uint16_t)value;
        schedule(s);return;
    }
    tpu_observe(s,offset,true);
    if(offset>=TPU_RAM&&offset<TPU_RAM+0x400){if(s->measured)s->ram[(offset-TPU_RAM)/2]=value;schedule(s);return;}
    switch(offset) {
    case TPU_CORRECTION:
        s->correction=value;
        /* C60 writes the desired corrected overflow, E022 remains
         * the active frame value until the next frame. */
        s->correction_pending=true;break;
    case TPU_OVERFLOW:
        s->overflow=value&0x7fff;s->correction_pending=false;
        if(s->count>s->overflow)s->count=0;
        break;
    case TPU_INT0:s->compare[0]=value&0x7fff;break;
    case TPU_INT1:s->compare[1]=value&0x7fff;break;
    case TPU_SKIP:
        s->skip=value;
        if(s->measured&&value)tpu_event_detail(s,46);
        if(value)qemu_log_mask(LOG_UNIMP,"pmb7850-tpu: frame skip not implemented\n");
        break;
    case TPU_TEAPB:if(s->measured)s->event_base=value&0x1ff;break;
    case TPU_TEAPT:if(s->measured)s->event_top=value&0x1ff;break;
    case TPU_TGERT:s->tgert=value;break;
    case TPU_TPARA:
        s->tpara=value;
        if(value&1){
            bool active=running(s);
            if(s->measured)tpu_event_outcome(s,active?5:6);
            /* Physical E-Gold reference labels E048 TGERB and E060 TINI.
             * Test the narrow absence of a live timer reset on TGERB. */
            if(!(s->measured&&s->tgerb_no_counter_reset&&active)){
                s->count=0;s->fraction=0;
            }
        }
        break;
    case TPU_CTRL:{
        bool was=running(s);
        unsigned old_control=s->control;
        s->control=s->measured?value&3:value;
        if(s->measured&&((old_control^s->control)&2))tpu_event_detail(s,(s->control&2)?44:45);
        if(!was && running(s)) {
            s->count=0;s->fraction=0;
            event_begin_frame(s);event_due(s);
            for(unsigned i=0;i<2;i++)if(s->compare[i]==0)fire(s,i);
        }
        break;
    }
    case TPU_COUNTER:break; /* live read-only counter */
    default:break;
    }
    schedule(s);
}
static void tpu_init(Object *obj) {
    Pmb7850Tpu *s=PMB7850_TPU(obj);
    s->timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,callback,s);
    qdev_init_gpio_out_named(DEVICE(obj),s->irq,"irq",2);
    qdev_init_gpio_out_named(DEVICE(obj),&s->gp2_irq,"GP2",1);
}
static void tpu_reset(Object *obj,ResetType type) {
    Pmb7850Tpu *s=PMB7850_TPU(obj);
    timer_del(s->timer);
    s->last_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    s->count=s->fraction=0;s->overflow=0x270f;
    s->compare[0]=s->compare[1]=s->correction=s->skip=s->tgert=s->tpara=s->control=0;
    s->correction_pending=false;s->event_base=s->event_top=0;
    memset(s->ram,0,sizeof(s->ram));memset(s->counts,0,sizeof(s->counts));
    s->event_valid=s->advancing=false;s->event_cursor=0;s->events=0;
    memset(s->rf_ram,0,sizeof(s->rf_ram));memset(s->rf_written,0,sizeof(s->rf_written));
    memset(s->rf_counts,0,sizeof(s->rf_counts));memset(s->event_outcome,0,sizeof(s->event_outcome));
    memset(s->event_detail,0,sizeof(s->event_detail));
}
static const Property tpu_props[]={DEFINE_PROP_BOOL("egold-measured",Pmb7850Tpu,measured,false),
    DEFINE_PROP_BOOL("egold-rfram",Pmb7850Tpu,rf_ram_enabled,false),
    DEFINE_PROP_BOOL("egold-tgerb-no-counter-reset",Pmb7850Tpu,tgerb_no_counter_reset,false),
    DEFINE_PROP_BOOL("egold-code11-gp2",Pmb7850Tpu,gp2_code11_candidate,false),
    DEFINE_PROP_BOOL("egold-compare1-fdis-independent",Pmb7850Tpu,compare1_fdis_candidate,false)};
static void tpu_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&regs;mc->get_window=tpu_window;mc->read=tpu_read;mc->write=tpu_write;
    device_class_set_props(DEVICE_CLASS(oc),tpu_props);
    RESETTABLE_CLASS(oc)->phases.hold=tpu_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_TPU,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Tpu),.instance_init=tpu_init,.class_init=tpu_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
