/* SPDX-License-Identifier: GPL-2.0-or-later */
/* C166 synchronous serial channel, master 8/12/16-bit transfers.
 * Register layout: Infineon C167CR data sheet table 8, confirmed by
 * C60 FW27 at 83A0C0, 83A11E, 83B654, 83C2CC. TX interrupt 45
 * (FF72, PEC dest F0B0) confirmed by guest; RX/ERR follow ITC map.
 * Virtual clock transfer timing; unsupported slave/sub-byte modes
 * are logged. No invented LCD pixels. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/core/irq.h"
#include "hw/core/qdev-clock.h"
#include "hw/ifx16/mod.h"
#include "hw/ssi/ssi.h"
#include "hw/ssi/ssi-port.h"
#define TYPE_PMB7850_SSC "pmb7850-ssc"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850SSC, PMB7850_SSC)
#define SSC_EN 0x8000
#define SSC_MS 0x4000
#define SSC_BSY 0x1000
#define SSC_LB 0x0080
#define SSC_RE 0x0200 /* operational receive error; same bit as programming REN */
#define SSC_HB 0x0010
enum { SSC_CON=0, SSC_BR=2, SSC_TB=4, SSC_RB=6 };
struct Pmb7850SSC {
    Ifx16Module parent_obj;
    SSIBus *bus;
    Clock *clock;
    qemu_irq irq[3], sclk, mtsr;
    QEMUTimer *timer;
    uint16_t con,br,tb,rb,shift;
    bool busy,full,rx_pending;
    uint16_t receive_error;
    uint64_t framed_started,framed_completed;
    uint64_t transfer_completed[16][2]; /* width and loopback, no payload */
    int64_t framed_first_ns,framed_last_ns,deadline_ns,word_start_ns;
    uint64_t word_duration_ns;
};
static const DebugReg ssc_reg[]={
    {"CON",SSC_CON,NULL,0},{"BR",SSC_BR,NULL,0},
    {"TB",SSC_TB,NULL,0},{"RB",SSC_RB,NULL,0},
};
static const DebugRegs ssc_regs={
    .regs=ssc_reg,.count=ARRAY_SIZE(ssc_reg),.reg_size=2,.addr_digits=4,
};
static void ssc_start_at(Pmb7850SSC *s,int64_t now) {
    if(s->busy || !s->full || (s->con&(SSC_EN|SSC_MS))!=(SSC_EN|SSC_MS))return;
    unsigned bits=(s->con&15)+1;
    if(bits!=8 && bits!=12 && bits!=16)qemu_log_mask(LOG_UNIMP,"pmb7850-ssc: transfer width %u\n",bits);
    s->shift=s->tb;s->full=false;s->busy=true;
    uint64_t ticks=2ULL*(s->br+1)*bits;
    uint64_t ns=MAX(clock_ticks_to_ns(s->clock,ticks),1);
    if(bits==12 && !s->framed_started++) {
        s->framed_first_ns=now;
        qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc12-clock hz=%" PRIu64 " word_ns=%" PRIu64 "\n",(uint64_t)clock_get_hz(s->clock),ns);
    }
    s->word_start_ns=now;s->word_duration_ns=ns;
    s->deadline_ns=now+ns;
    timer_mod(s->timer,s->deadline_ns);
    /* TX request when the transmit buffer is available for the next word. */
    qemu_irq_pulse(s->irq[0]);
}
static void ssc_start(Pmb7850SSC *s) {
    ssc_start_at(s,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
}
static void ssc_complete(void *opaque) {
    Pmb7850SSC *s=opaque;
    unsigned bits=(s->con&15)+1;
    uint16_t value=s->shift;
    uint16_t rx=0;
    unsigned route=2; /* unsupported/no bus dispatch */
    bool lb = !!(s->con & SSC_LB);
    /* C166S V1 SubSystem UM 11-6, LB connects receive to transmit output
     * in half-duplex mode; 11-13 describes the shared external data line.
     * Keep legacy behavior as the exact control until PMB7850 is verified.
     * Opt-in candidate retains the original RX echo while forwarding the
     * actual guest-programmed TX frame to the existing modeled SSI bus. */
    bool half_duplex_tx = lb && g_strcmp0(g_getenv("EGOLD_SSC_HALF_DUPLEX_TX"), "1") == 0;
    if(lb && !half_duplex_tx){rx=value;route=0;}
    else if(bits==12) {
        /* C60 uses 12 MSB-first clocks for one RGB444 pixel.
         * Preserve the frame width on the internal SSI bus; do not truncate,
         * pad to 16 bits, or discard the high nibble. */
        if(s->con&SSC_HB){
            route=1;
            rx=ssi_transfer(s->bus,SSI_FRAMED_WORD(12,value&0xfff))&0xfff;
        }
        else
            qemu_log_mask(LOG_UNIMP,"pmb7850-ssc: 12-bit LSB-first mode unsupported\n");
    } else if(bits==8 || bits==16) {
        route=1;
        if(s->con&SSC_HB) {
            for(int i=bits-8;i>=0;i-=8)
                rx|=(ssi_transfer(s->bus,(value>>i)&255)&255)<<i;
        } else {
            for(unsigned i=0;i<bits;i+=8)
                rx|=(ssi_transfer(s->bus,(value>>i)&255)&255)<<i;
        }
    }
    if (half_duplex_tx) {
        rx = value;
        if (route == 1) route = 3;
    }
    if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0)
        qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc-dispatch route=%u bits=%u virtual_ns=%" PRId64 "\n",route,bits,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
    if(bits==12) {
        s->framed_completed++;
        s->framed_last_ns=s->deadline_ns;
    }
    /* Record only transfer category, completion count and virtual time.
     * CPU-side traces miss PEC-generated writes. Powers of two bound logs
     * even for long-running display streaming; never log the word. */
    unsigned loopback=!!(s->con&SSC_LB);
    uint64_t count=++s->transfer_completed[bits-1][loopback];
    if(!(count&(count-1)))
        qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc-complete bits=%u loopback=%u count=%" PRIu64 " virtual_ns=%" PRId64 "\\n",bits,loopback,count,s->deadline_ns);
    /* C167CR UM 12.6: new data overwrites an unread receive buffer;
     * the flag latches even if the corresponding interrupt is disabled.
     * Related PMB7850 SSC candidate; other unmodeled errors unchanged. */
    if(s->rx_pending) {
        s->receive_error=SSC_RE;
        if(s->con&SSC_RE)qemu_irq_pulse(s->irq[2]);
    }
    s->rb=rx;s->rx_pending=true;s->busy=false;
    qemu_irq_pulse(s->irq[1]);
    /* A queued word shifts immediately at the previous physical deadline,
     * not at a delayed host callback timestamp. */
    ssc_start_at(s,s->deadline_ns);
}
/* C167CR UM 12-4: the operational low nibble is a shift counter.
 * Candidate reports counted shift bits while busy, derived from the same
 * virtual deadline as transfer completion. Physical PMB-specific idle
 * count/direction is not measured, so retain the existing idle value. */
static unsigned ssc_bit_count(Pmb7850SSC *s) {
    if(!s->busy||!s->word_duration_ns)return 0;
    int64_t elapsed=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)-s->word_start_ns;
    unsigned bits=(s->con&15)+1;
    if(elapsed<=0)return 0;
    uint64_t shifted=((uint64_t)elapsed>=s->word_duration_ns)?bits:
                     ((uint64_t)elapsed*bits)/s->word_duration_ns;
    return shifted&15;
}
static uint32_t ssc_read(Ifx16Module *module,uint32_t offset) {
    Pmb7850SSC *s=PMB7850_SSC(module);
    switch(offset) {
    case SSC_CON:return (s->con&SSC_EN)?(s->con&0xc000)|(s->busy?SSC_BSY:0)|s->receive_error|ssc_bit_count(s):s->con;
    case SSC_BR:return s->br;
    case SSC_TB:return s->tb;
    case SSC_RB:s->rx_pending=false;return s->rb;
    default:return 0;
    }
}
static void ssc_write(Ifx16Module *module,uint32_t offset,uint32_t value) {
    Pmb7850SSC *s=PMB7850_SSC(module);
    switch(offset) {
    case SSC_CON: {
        bool old_en = !!(s->con & SSC_EN);
        /* Operational status flags are software writable; programming
         * mode writes configure instead of clearing a pending status. */
        if(s->con&SSC_EN)s->receive_error=value&SSC_RE;
        if(!(value&SSC_EN)) {
            if(s->con&SSC_EN)for(unsigned i=0;i<16;i++)for(unsigned lb=0;lb<2;lb++)
                if(s->transfer_completed[i][lb])
                    qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc-complete bits=%u loopback=%u count=%" PRIu64 " virtual_ns=%" PRId64 "\n",i+1,lb,s->transfer_completed[i][lb],qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
            if(s->framed_started) {
                qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc12-end started=%" PRIu64 " completed=%" PRIu64 " span_ns=%" PRId64 " busy=%u queued=%u\n",s->framed_started,s->framed_completed,s->framed_last_ns-s->framed_first_ns,(unsigned)s->busy,(unsigned)s->full);
                s->framed_started=s->framed_completed=0;
                s->framed_first_ns=s->framed_last_ns=0;
            }
            timer_del(s->timer);s->busy=s->full=false;
            /* C167CR UM 12-4: the pre-write EN selects the target bank.
             * Disabling during operation must not reinterpret bit count or
             * error status as the next programming configuration. */
            s->con=(s->con&SSC_EN)?(s->con&0x3fff)|(value&0xc000):value;
        } else if(!(s->con&SSC_EN)) {
            s->con=value;ssc_start(s);
        } else {
            s->con=(s->con&0x3fff)|(value&0xc000);
        }
        if (g_strcmp0(g_getenv("EGOLD_B102_PATH"), "1") == 0)
            qemu_log_mask(LOG_GUEST_ERROR,"egold-ssc-config old_en=%u en=%u master=%u lb=%u bits=%u virtual_ns=%" PRId64 "\n",
                          old_en, !!(s->con & SSC_EN), !!(s->con & SSC_MS),
                          !!(s->con & SSC_LB), (s->con & 15) + 1,
                          qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
        break;
    }
    case SSC_BR:s->br=value;break;
    case SSC_TB:
        if(s->full)qemu_irq_pulse(s->irq[2]);
        s->tb=value;s->full=true;ssc_start(s);
        break;
    }
}
static void ssc_gpio_in(void *opaque,int n,int level){}
static void ssc_init(Object *obj) {
    Pmb7850SSC *s=PMB7850_SSC(obj);DeviceState *dev=DEVICE(obj);
    s->clock=qdev_init_clock_in(dev,"clk",NULL,NULL,0);
    s->timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,ssc_complete,s);
    s->bus=ssi_create_bus(dev,TYPE_PMB7850_SSC);
    static const char *const lines[SSI_SERIAL_PINS]={
        [SSI_SERIAL_PIN_SCLK]="SCLK",[SSI_SERIAL_PIN_MTSR]="MTSR",[SSI_SERIAL_PIN_MRST]="MRST",
    };
    qdev_init_gpio_out_named(dev,&s->sclk,"SCLK",1);
    qdev_init_gpio_out_named(dev,&s->mtsr,"MTSR",1);
    qdev_init_gpio_in_named(dev,ssc_gpio_in,"MRST",1);
    qdev_init_gpio_out_named(dev,s->irq,"irq",3);
    pin_group_add_bus(dev,"SSI",&ssi_serial_pin_protocol,lines,BUS(s->bus));
}
static void ssc_reset(Object *obj,ResetType type) {
    Pmb7850SSC *s=PMB7850_SSC(obj);
    timer_del(s->timer);s->con=s->br=s->tb=s->rb=s->shift=0;
    s->busy=s->full=s->rx_pending=false;s->receive_error=0;
    s->framed_started=s->framed_completed=0;
    memset(s->transfer_completed,0,sizeof(s->transfer_completed));
    s->framed_first_ns=s->framed_last_ns=s->deadline_ns=s->word_start_ns=0;
    s->word_duration_ns=0;
}
static void ssc_finalize(Object *obj) {
    timer_free(PMB7850_SSC(obj)->timer);
}
static void ssc_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&ssc_regs;mc->read=ssc_read;mc->write=ssc_write;
    RESETTABLE_CLASS(oc)->phases.hold=ssc_reset;
}
static const TypeInfo ssc_type={
    .name=TYPE_PMB7850_SSC,.parent=TYPE_IFX16_MODULE,
    .instance_size=sizeof(Pmb7850SSC),.instance_init=ssc_init,
    .instance_finalize=ssc_finalize,.class_init=ssc_class_init,
};
static void ssc_register_types(void){type_register_static(&ssc_type);}
type_init(ssc_register_types)
