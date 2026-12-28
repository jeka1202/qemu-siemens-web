/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental PMB7850 TWI controller and D0950 register shadow.
 * C60 FW27 native trace 52217224456: EC80=0162 (START, slave 0x31 write),
 * EC82=0003 (register), EC84=0032 (data), EC14=2, EC12.0 starts;
 * firmware polls EC12.1 completion, clears it, then checks EC12.3 error.
 * EC16 data read is evidenced by original firmware at 82BDDE.
 * D0950's two-wire interface is documented in the C60 service manual
 * section 8.1. Actual register definitions/reset values are not known.
 * Only slave address 0x31 is accepted; unobserved reset reads are
 * logged and return a provisional zero, not a hardware certification. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/ifx16/mod.h"
#define TYPE_PMB7850_TWI "pmb7850-twi"
OBJECT_DECLARE_SIMPLE_TYPE(Pmb7850Twi, PMB7850_TWI)
enum { CONTROL=0x12, COUNT=0x14, DATA=0x16, BUFFER=0x80, WORDS=64 };
enum WireState { WIRE_IDLE, WIRE_RX, WIRE_ACK, WIRE_TX, WIRE_MASTER_ACK, WIRE_IGNORE };
struct Pmb7850Twi {
    Ifx16Module parent_obj;
    uint16_t control,count,data,buffer[WORDS];
    uint8_t pmic[256], selected_reg;
    bool known[256];
    int64_t deadline;
    enum WireState wire_state;
    bool wire_scl, wire_master_sda, wire_pull_low, wire_ack, wire_ack_clocked;
    bool wire_address, wire_reg, wire_read, wire_master_ack;
    uint8_t wire_byte, wire_bits;
};
static const DebugReg regs[]={
    {"CONTROL",CONTROL,NULL,0}, {"COUNT",COUNT,NULL,0}, {"DATA",DATA,NULL,0},
    {"BUF0",BUFFER+0,NULL,0},
    {"BUF1",BUFFER+2,NULL,0},
    {"BUF2",BUFFER+4,NULL,0},
    {"BUF3",BUFFER+6,NULL,0},
    {"BUF4",BUFFER+8,NULL,0},
    {"BUF5",BUFFER+10,NULL,0},
    {"BUF6",BUFFER+12,NULL,0},
    {"BUF7",BUFFER+14,NULL,0},
    {"BUF8",BUFFER+16,NULL,0},
    {"BUF9",BUFFER+18,NULL,0},
    {"BUF10",BUFFER+20,NULL,0},
    {"BUF11",BUFFER+22,NULL,0},
    {"BUF12",BUFFER+24,NULL,0},
    {"BUF13",BUFFER+26,NULL,0},
    {"BUF14",BUFFER+28,NULL,0},
    {"BUF15",BUFFER+30,NULL,0},
    {"BUF16",BUFFER+32,NULL,0},
    {"BUF17",BUFFER+34,NULL,0},
    {"BUF18",BUFFER+36,NULL,0},
    {"BUF19",BUFFER+38,NULL,0},
    {"BUF20",BUFFER+40,NULL,0},
    {"BUF21",BUFFER+42,NULL,0},
    {"BUF22",BUFFER+44,NULL,0},
    {"BUF23",BUFFER+46,NULL,0},
    {"BUF24",BUFFER+48,NULL,0},
    {"BUF25",BUFFER+50,NULL,0},
    {"BUF26",BUFFER+52,NULL,0},
    {"BUF27",BUFFER+54,NULL,0},
    {"BUF28",BUFFER+56,NULL,0},
    {"BUF29",BUFFER+58,NULL,0},
    {"BUF30",BUFFER+60,NULL,0},
    {"BUF31",BUFFER+62,NULL,0},
    {"BUF32",BUFFER+64,NULL,0},
    {"BUF33",BUFFER+66,NULL,0},
    {"BUF34",BUFFER+68,NULL,0},
    {"BUF35",BUFFER+70,NULL,0},
    {"BUF36",BUFFER+72,NULL,0},
    {"BUF37",BUFFER+74,NULL,0},
    {"BUF38",BUFFER+76,NULL,0},
    {"BUF39",BUFFER+78,NULL,0},
    {"BUF40",BUFFER+80,NULL,0},
    {"BUF41",BUFFER+82,NULL,0},
    {"BUF42",BUFFER+84,NULL,0},
    {"BUF43",BUFFER+86,NULL,0},
    {"BUF44",BUFFER+88,NULL,0},
    {"BUF45",BUFFER+90,NULL,0},
    {"BUF46",BUFFER+92,NULL,0},
    {"BUF47",BUFFER+94,NULL,0},
    {"BUF48",BUFFER+96,NULL,0},
    {"BUF49",BUFFER+98,NULL,0},
    {"BUF50",BUFFER+100,NULL,0},
    {"BUF51",BUFFER+102,NULL,0},
    {"BUF52",BUFFER+104,NULL,0},
    {"BUF53",BUFFER+106,NULL,0},
    {"BUF54",BUFFER+108,NULL,0},
    {"BUF55",BUFFER+110,NULL,0},
    {"BUF56",BUFFER+112,NULL,0},
    {"BUF57",BUFFER+114,NULL,0},
    {"BUF58",BUFFER+116,NULL,0},
    {"BUF59",BUFFER+118,NULL,0},
    {"BUF60",BUFFER+120,NULL,0},
    {"BUF61",BUFFER+122,NULL,0},
    {"BUF62",BUFFER+124,NULL,0},
    {"BUF63",BUFFER+126,NULL,0},
};
static const DebugRegs debug_regs={.regs=regs,.count=ARRAY_SIZE(regs),.reg_size=2,.addr_digits=4};
static void twi_complete(Pmb7850Twi *s) {
    if (!s->deadline || qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)<s->deadline) return;
    s->deadline=0;
    s->control &= ~1;
    s->control |= 2;
    unsigned n=s->count;
    uint16_t first=s->buffer[0];
    DEBUG_LOG(&s->parent_obj.dbg,"TWI transaction n=%u words=%04x %04x %04x %04x\n",n,first,s->buffer[1],s->buffer[2],s->buffer[3]);
    if (!n || n>=WORDS || (first&0x1fe)!=0x162) {
        s->control |= 8;
        qemu_log_mask(LOG_UNIMP,"pmb7850-twi: unknown descriptor %04x count %u\n",first,n);
        return;
    }
    for (unsigned i=0;i<=n;i++) {
        if ((s->buffer[i]&0x100) && ((s->buffer[i]&0xfe)!=0x62)) {
            s->control |= 8;
            qemu_log_mask(LOG_UNIMP,"pmb7850-twi: unknown repeated start %04x\n",s->buffer[i]);
            return;
        }
    }
    bool read=first&1;
    if (!read && n>=1 && !(s->buffer[1]&0x100)) {
        s->selected_reg=s->buffer[1]&0xff;
        for (unsigned i=2;i<=n;i++) {
            if (s->buffer[i]&0x100) { read=s->buffer[i]&1; break; }
            uint8_t reg=s->selected_reg++;
            s->pmic[reg]=s->buffer[i]&0xff; s->known[reg]=true;
            DEBUG_LOG(&s->parent_obj.dbg,"D0950 shadow write %02x=%02x\n",reg,s->pmic[reg]);
        }
    } else if (!read && n>=1 && (s->buffer[1]&0x101)==0x101) {
        read=true;
    }
    if (read) {
        uint8_t reg=s->selected_reg++;
        s->data=s->pmic[reg];
        if (!s->known[reg]) qemu_log_mask(LOG_UNIMP,"pmb7850-twi: provisional D0950 reset read %02x\n",reg);
        DEBUG_LOG(&s->parent_obj.dbg,"D0950 shadow read %02x=%02x\n",reg,s->data);
    }
}
/* A second transport for the same D0950 register shadow. The actual MC60
 * FW10 open-drain traces decode repeated address 0x31 writes and NACK;
 * P6.12 is SCL and P6.13 SDA in the opt-in MC60 hypothesis.
 * Only 0x31 responds; other addresses are ignored. No automatic IRQ or
 * successful transaction is fabricated. Reset register values remain
 * provisional as in the MMIO TWI implementation. */
static void wire_begin_tx(Pmb7850Twi *s) {
    uint8_t reg=s->selected_reg++;
    s->wire_byte=s->pmic[reg];
    if(!s->known[reg]) qemu_log_mask(LOG_UNIMP,
        "pmb7850-twi: provisional D0950 reset read %02x\n",reg);
    s->wire_bits=0;s->wire_state=WIRE_TX;
    s->wire_pull_low=!(s->wire_byte&0x80);
}
static void wire_rx_byte(Pmb7850Twi *s) {
    if(s->wire_address) {
        s->wire_address=false;
        s->wire_ack=(s->wire_byte>>1)==0x31;
        s->wire_read=s->wire_byte&1;
        s->wire_reg=!s->wire_read;
        DEBUG_LOG(&s->parent_obj.dbg,"GPIO I2C address %02x %s %s\n",
            s->wire_byte>>1,s->wire_read?"read":"write",s->wire_ack?"ACK":"NACK");
    } else if(s->wire_reg) {
        s->selected_reg=s->wire_byte;s->wire_reg=false;s->wire_ack=true;
    } else {
        uint8_t reg=s->selected_reg++;
        s->pmic[reg]=s->wire_byte;s->known[reg]=true;s->wire_ack=true;
        DEBUG_LOG(&s->parent_obj.dbg,"GPIO D0950 shadow write register %02x\n",reg);
    }
}
bool pmb7850_twi_gpio_sda(DeviceState *dev) {
    return !PMB7850_TWI(dev)->wire_pull_low;
}
void pmb7850_twi_gpio_update(DeviceState *dev,bool scl,bool master_sda) {
    Pmb7850Twi *s=PMB7850_TWI(dev);
    bool rise=!s->wire_scl&&scl,fall=s->wire_scl&&!scl;
    bool data_change=s->wire_master_sda!=master_sda;
    if(s->wire_scl&&scl&&data_change&&!s->wire_pull_low) {
        if(!master_sda) {
            s->wire_state=WIRE_RX;s->wire_address=true;s->wire_reg=false;
            s->wire_read=false;s->wire_byte=s->wire_bits=0;s->wire_ack_clocked=false;
        } else {
            s->wire_state=WIRE_IDLE;s->wire_pull_low=false;
        }
    } else if(rise) {
        switch(s->wire_state) {
        case WIRE_RX:
            s->wire_byte=(s->wire_byte<<1)|master_sda;
            if(++s->wire_bits==8) wire_rx_byte(s);
            break;
        case WIRE_ACK:s->wire_ack_clocked=true;break;
        case WIRE_TX:s->wire_bits++;break;
        case WIRE_MASTER_ACK:
            s->wire_master_ack=!master_sda;
            s->wire_ack_clocked=true;
            break;
        default:break;
        }
    } else if(fall) {
        switch(s->wire_state) {
        case WIRE_RX:
            if(s->wire_bits==8) {
                s->wire_state=WIRE_ACK;s->wire_pull_low=s->wire_ack;
                s->wire_ack_clocked=false;
            }
            break;
        case WIRE_ACK:
            if(s->wire_ack_clocked) {
                s->wire_pull_low=false;
                if(!s->wire_ack)s->wire_state=WIRE_IGNORE;
                else if(s->wire_read)wire_begin_tx(s);
                else {s->wire_state=WIRE_RX;s->wire_byte=s->wire_bits=0;}
            }
            break;
        case WIRE_TX:
            if(s->wire_bits==8) {
                s->wire_pull_low=false;s->wire_state=WIRE_MASTER_ACK;
                s->wire_ack_clocked=false;
            } else s->wire_pull_low=!(s->wire_byte&(0x80>>s->wire_bits));
            break;
        case WIRE_MASTER_ACK:
            if(s->wire_ack_clocked) {
                if(s->wire_master_ack)wire_begin_tx(s);
                else {s->wire_state=WIRE_IGNORE;s->wire_pull_low=false;}
            }
            break;
        default:break;
        }
    }
    s->wire_scl=scl;s->wire_master_sda=master_sda;
}
static uint32_t twi_read(Ifx16Module *module,uint32_t offset) {
    Pmb7850Twi *s=PMB7850_TWI(module);twi_complete(s);
    if(offset==CONTROL)return s->control;
    if(offset==COUNT)return s->count;
    if(offset==DATA)return s->data;
    if(offset>=BUFFER && offset<BUFFER+2*WORDS)return s->buffer[(offset-BUFFER)/2];
    return 0;
}
static void twi_write(Ifx16Module *module,uint32_t offset,uint32_t value) {
    Pmb7850Twi *s=PMB7850_TWI(module);twi_complete(s);
    if(offset==CONTROL) {
        if(!(s->control&1)&&(value&1)) {
            /* Nominal 100 kHz, nine wire clocks per byte. */
            s->deadline=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+90000*(MIN(s->count,WORDS)+1);
        }
        s->control=value;
    } else if(offset==COUNT)s->count=value;
    else if(offset==DATA)s->data=value;
    else if(offset>=BUFFER&&offset<BUFFER+2*WORDS)s->buffer[(offset-BUFFER)/2]=value;
}
static void twi_reset(Object *obj,ResetType type) {
    Pmb7850Twi *s=PMB7850_TWI(obj);
    s->control=s->count=s->data=0;s->selected_reg=0;s->deadline=0;
    s->wire_state=WIRE_IDLE;s->wire_scl=s->wire_master_sda=true;
    s->wire_pull_low=s->wire_ack=s->wire_ack_clocked=false;
    s->wire_address=s->wire_reg=s->wire_read=s->wire_master_ack=false;
    s->wire_byte=s->wire_bits=0;
    memset(s->buffer,0,sizeof(s->buffer));memset(s->pmic,0,sizeof(s->pmic));memset(s->known,0,sizeof(s->known));
}
static void twi_class_init(ObjectClass *oc,const void *unused) {
    Ifx16ModuleClass *mc=IFX16_MODULE_CLASS(oc);
    mc->regs=&debug_regs;mc->read=twi_read;mc->write=twi_write;
    RESETTABLE_CLASS(oc)->phases.hold=twi_reset;
}
static const TypeInfo twi_type={.name=TYPE_PMB7850_TWI,.parent=TYPE_IFX16_MODULE,.instance_size=sizeof(Pmb7850Twi),.class_init=twi_class_init};
static void twi_register_types(void){type_register_static(&twi_type);}
type_init(twi_register_types)
