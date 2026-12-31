/* SPDX-License-Identifier: GPL-2.0-or-later */
/* PMB7850 no-card SIM interface. Public C60 hwdb register definitions,
 * measured RXSPC and CHTIMER reset. UART timing uses documented BRF / ETU.
 * No card identity, ATR, protocol response or network service synthesized. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/ifx16/mod.h"
#include "hw/core/irq.h"
#include "hw/core/qdev-properties.h"
#define TYPE_PMB7850_SIM "pmb7850-sim"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Sim, PMB7850_SIM)
enum {
    CTRL=0x00,BRF=0x02,STATUS=0x04,IRQEN=0x06,TX=0x08,RX=0x0a,
    INS=0x0c,P3=0x0e,SW1=0x10,SW2=0x12,RXSPC=0x14,TXSPC=0x16,
    CHTIMER1=0x1a,CHTIMER2=0x1c
};
enum { SIMEN=8,SIMVCC=16,SIMRST=32,SIMPDWN=512,SIMON=1024,CLKSEL=2048,UARTON=8192 };
enum { UARTOK=1,PARINT=2,OVRRUN=4,T0END=8,SIMDET=16,CHTIMEOUT=32 };
struct Pmb7850Sim {
    Ifx16Module parent_obj;
    QEMUTimer *character_timer,*tx_timer,*down_timer;
    qemu_irq irq[2];
    bool enabled,tx_pending;
    uint16_t con,brf,status,irqen,ins,p3,rxspc,txspc;
    uint32_t chtimer;
    uint64_t counts[8];
};
static const DebugReg sim_reg[]={
    {"CTRL",CTRL,NULL,0},{"BRF",BRF,NULL,0},{"STATUS",STATUS,NULL,0},
    {"IRQEN",IRQEN,NULL,0},{"TX",TX,NULL,0},{"RX",RX,NULL,0},
    {"INS",INS,NULL,0},{"P3",P3,NULL,0},{"SW1",SW1,NULL,0},{"SW2",SW2,NULL,0},
    {"RXSPC",RXSPC,NULL,0},{"TXSPC",TXSPC,NULL,0},{"CHTIMER1",CHTIMER1,NULL,0},{"CHTIMER2",CHTIMER2,NULL,0}
};
static const DebugRegs sim_regs={.regs=sim_reg,.count=ARRAY_SIZE(sim_reg),.reg_size=2,.addr_digits=4};
static void observe(Pmb7850Sim *s,uint32_t o,bool write){
    unsigned group=o==CTRL?0:o==STATUS?1:(o>=TX&&o<=SW2)?3:2;
    unsigned k=group+(write?4:0);
    uint64_t n=++s->counts[k];
    if(n<=4||(n&(n-1))==0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-sim: ns=%" PRId64 " group=%u write=%u count=%" PRIu64 "\n",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),group,write,n);
}
static bool uart_running(Pmb7850Sim *s){
    return (s->con&(SIMEN|UARTON|SIMON|SIMVCC))==(SIMEN|UARTON|SIMON|SIMVCC)&&s->brf>=2;
}
static uint64_t etu_ns(Pmb7850Sim *s,uint32_t count){
    /* 3.25 MHz or 1.08 MHz card clock; ETU=4*BRF clock cycles. */
    uint64_t clocks=(uint64_t)count*4*s->brf*((s->con&CLKSEL)?3:1);
    return (clocks/3250000)*1000000000ULL+((clocks%3250000)*1000000000ULL+3249999)/3250000;
}
static void raise_status(Pmb7850Sim *s,uint16_t flag){
    s->status|=flag;
    if((flag&UARTOK)&&(s->irqen&1))qemu_irq_pulse(s->irq[0]);
    if((flag&OVRRUN)&&(s->irqen&4))qemu_irq_pulse(s->irq[1]);
    if((flag&CHTIMEOUT)&&(s->irqen&16))qemu_irq_pulse(s->irq[1]);
}
static void rearm_char(Pmb7850Sim *s){
    timer_del(s->character_timer);
    if(uart_running(s)&&(s->con&SIMRST)&&s->chtimer)
        timer_mod(s->character_timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+etu_ns(s,s->chtimer));
}
static void char_expired(void *opaque){
    Pmb7850Sim *s=opaque;
    if(uart_running(s))raise_status(s,CHTIMEOUT);
}
static void tx_expired(void *opaque){
    Pmb7850Sim *s=opaque;s->tx_pending=false;
    if(uart_running(s)){
        raise_status(s,UARTOK);
        rearm_char(s);
    }
}
static void down_expired(void *opaque){
    Pmb7850Sim *s=opaque;
    s->con&=~(SIMEN|SIMON|SIMRST|SIMVCC);
    timer_del(s->character_timer);timer_del(s->tx_timer);s->tx_pending=false;
}
static uint32_t sim_read(Ifx16Module *m,uint32_t o){
    Pmb7850Sim *s=PMB7850_SIM(m);
    if(!s->enabled)return 0;
    observe(s,o,false);
    switch(o){
    case CTRL:return s->con;case BRF:return s->brf;case STATUS:return s->status&~SIMDET;
    case IRQEN:return s->irqen;case INS:return s->ins;case P3:return s->p3;
    case RXSPC:return s->rxspc;case TXSPC:return s->txspc;
    case CHTIMER1:return s->chtimer&0xffff;case CHTIMER2:return s->chtimer>>16;
    /* No incoming byte, SW1/SW2 or ATR when no card is connected. */
    default:return 0;
    }
}
static void sim_write(Ifx16Module *m,uint32_t o,uint32_t v){
    Pmb7850Sim *s=PMB7850_SIM(m);
    if(!s->enabled)return;
    observe(s,o,true);
    switch(o){
    case CTRL:{
        uint16_t previous=s->con;s->con=v&0x7fff;
        if(s->con&SIMPDWN)timer_mod(s->down_timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+385);
        else timer_del(s->down_timer);
        if(!uart_running(s)){timer_del(s->tx_timer);s->tx_pending=false;}
        if(previous!=s->con)rearm_char(s);
        break;
    }
    case BRF:s->brf=v&0x7f;rearm_char(s);break;
    case STATUS:s->status&=~((~v)&(PARINT|OVRRUN|T0END|CHTIMEOUT));break;
    case IRQEN:s->irqen=v&0x3f;break;
    case TX:
        s->status&=~UARTOK;
        if(s->tx_pending){raise_status(s,OVRRUN);break;}
        if(uart_running(s)){
            s->tx_pending=true;
            timer_mod(s->tx_timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+etu_ns(s,12+s->txspc));
        }
        break;
    case INS:s->ins=v&0x1ff;s->status&=~(T0END|CHTIMEOUT);rearm_char(s);break;
    case P3:s->p3=v&0xff;break;
    case RXSPC:s->rxspc=v&0xff;break;
    case TXSPC:s->txspc=v&0xff;break;
    case CHTIMER1:s->chtimer=(s->chtimer&0xff0000)|(v&0xffff);rearm_char(s);break;
    case CHTIMER2:s->chtimer=(s->chtimer&0xffff)|((v&0xff)<<16);rearm_char(s);break;
    default:break;
    }
}
static void sim_init(Object *obj){
    Pmb7850Sim *s=PMB7850_SIM(obj);
    s->character_timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,char_expired,s);
    s->tx_timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,tx_expired,s);
    s->down_timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,down_expired,s);
    qdev_init_gpio_out_named(DEVICE(obj),s->irq,"irq",2);
}
static void sim_reset(Object *obj,ResetType type){
    Pmb7850Sim *s=PMB7850_SIM(obj);
    timer_del(s->character_timer);timer_del(s->tx_timer);timer_del(s->down_timer);
    s->con=s->status=s->irqen=s->ins=s->p3=s->txspc=0;
    s->brf=0x5d; /* related PMB7870 reset, not measured on C60 */
    s->rxspc=0x28;s->chtimer=0x2580;s->tx_pending=false;
    memset(s->counts,0,sizeof(s->counts));
}
static const Property props[]={DEFINE_PROP_BOOL("egold-no-card",Pmb7850Sim,enabled,false)};
static void sim_class_init(ObjectClass *oc,const void *unused){
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&sim_regs;mc->read=sim_read;mc->write=sim_write;
    device_class_set_props(DEVICE_CLASS(oc),props);
    RESETTABLE_CLASS(oc)->phases.hold=sim_reset;
}
static const TypeInfo type={.name=TYPE_PMB7850_SIM,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850Sim),.instance_init=sim_init,.class_init=sim_class_init};
static void register_types(void){type_register_static(&type);}
type_init(register_types)
