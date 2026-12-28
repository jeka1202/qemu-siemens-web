/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Epson S1D15G14, 101x80 Siemens panel, 104x84 internal GRAM.
 * Epson rev1.4 command table and RAM write modes (2=256-colour
 * indexed, 3=packed RGB444). C60 selects this panel as DisplayID 0x25.
 * Digital display writes only; analog voltage/gamma and scrolling
 * are not fully modelled. Never draw a synthetic firmware menu. */
#include "qemu/osdep.h"
#include "qemu/log.h"
#include "hw/lcd/lcd.h"
#define TYPE_S1D15G14 "s1d15g14"
OBJECT_DECLARE_SIMPLE_TYPE(S1D15G14State, S1D15G14)
static const LCDGeometry geometry={
    .width=101,.height=80,.gram_width=104,.gram_height=84,
};
struct S1D15G14State {
    LCDState parent;
    uint8_t format, madctl, palette[20];
    bool sleeping, display;
    uint64_t ram_bytes, ram_nonzero, pixels_written, pixels_nonzero, ram_words12;
};
static uint32_t rgb444(uint16_t v) {
    return (((v>>8)&15)*17<<16)|(((v>>4)&15)*17<<8)|((v&15)*17);
}
static void eps_dirty(LCDState *lcd,int x,int y) {
    x-=lcd->gram_x;y-=lcd->gram_y;
    if(x<0||y<0||x>=lcd->width||y>=lcd->height)return;
    lcd->dirty.x1=MIN(lcd->dirty.x1,x);lcd->dirty.x2=MAX(lcd->dirty.x2,x);
    lcd->dirty.y1=MIN(lcd->dirty.y1,y);lcd->dirty.y2=MAX(lcd->dirty.y2,y);
}
static void eps_pixel(LCDState *lcd,uint32_t pixel) {
    S1D15G14State *s=S1D15G14(lcd);
    int x=lcd->buffer_x,y=lcd->buffer_y;
    if(x>=0&&x<lcd->gram_width&&y>=0&&y<lcd->gram_height) {
        lcd->gram[y*lcd->gram_width+x]=pixel;eps_dirty(lcd,x,y);
        s->pixels_written++;
        s->pixels_nonzero+=pixel!=0;
    }
    if(lcd->am==LCD_AM_VERTICAL) {
        if(++y>lcd->window.y2) {
            y=lcd->window.y1;if(++x>lcd->window.x2)x=lcd->window.x1;
        }
    } else {
        if(++x>lcd->window.x2) {
            x=lcd->window.x1;if(++y>lcd->window.y2)y=lcd->window.y1;
        }
    }
    lcd->buffer_x=x;lcd->buffer_y=y;
}
static void eps_report(S1D15G14State *s) {
    qemu_log_mask(LOG_GUEST_ERROR, "egold-lcd-aggregate bytes=%" PRIu64 " nonzero_bytes=%" PRIu64 " pixels=%" PRIu64 " nonzero_pixels=%" PRIu64 " words12=%" PRIu64 "\n",
                  s->ram_bytes,s->ram_nonzero,s->pixels_written,s->pixels_nonzero,s->ram_words12);
}
static void eps_framed_ram_word(LCDState *lcd,uint32_t value,unsigned width) {
    S1D15G14State *s=S1D15G14(lcd);
    if(width!=12 || s->format!=3) {
        qemu_log_mask(LOG_UNIMP,"s1d15g14: framed RAM transfer width=%u format=%u unsupported\n",width,s->format);
        return;
    }
    /* RGB444 is a continuous serial bit stream. A complete 12-bit frame
     * gives one pixel, including when a previous byte left partial bits. */
    uint32_t packed=(lcd->tmp_pixel<<12)|(value&0xfff),bits=lcd->tmp_index;
    eps_pixel(lcd,rgb444((packed>>bits)&0xfff));
    lcd->tmp_pixel=packed&((1u<<bits)-1);
    s->ram_words12++;
    if(s->ram_words12==1 || !(s->ram_words12&63))eps_report(s);
}
static void eps_write_bytes(LCDState *lcd,uint32_t tail,uint32_t head) {
    S1D15G14State *s=S1D15G14(lcd);
    uint32_t packed=lcd->tmp_pixel,bits=lcd->tmp_index;
    while(tail!=head) {
        uint8_t b=lcd->ram_queue[tail++%(64*1024)];
        s->ram_bytes++;
        s->ram_nonzero+=b!=0;
        if(s->format==2) {
            unsigned r=s->palette[b>>5]&15,g=s->palette[8+((b>>2)&7)]&15,bl=s->palette[16+(b&3)]&15;
            eps_pixel(lcd,rgb444((r<<8)|(g<<4)|bl));
        } else {
            packed=(packed<<8)|b;bits+=8;
            if(bits>=12) {
                bits-=12;eps_pixel(lcd,rgb444((packed>>bits)&0xfff));
                packed&=(1u<<bits)-1;
            }
        }
    }
    lcd->tmp_pixel=packed;lcd->tmp_index=bits;
    eps_report(s);
}
static void eps_update(LCDState *lcd) {
    S1D15G14State *s=S1D15G14(lcd);
    lcd_set_addr_mode(lcd,(s->madctl&0x20)?LCD_AM_VERTICAL:LCD_AM_HORIZONTAL,LCD_AC_INC,LCD_AC_INC);
    lcd_set_output_bgr(lcd,!!(s->madctl&8));
    lcd_set_transform(lcd,!!(s->madctl&0x40),!!(s->madctl&0x80));
    lcd_set_output_blank(lcd,s->sleeping||!s->display);
}
static void eps_reset(LCDState *lcd) {
    S1D15G14State *s=S1D15G14(lcd);
    s->format=3;s->madctl=0;s->sleeping=true;s->display=false;
    s->ram_bytes=s->ram_nonzero=s->pixels_written=s->pixels_nonzero=s->ram_words12=0;
    memset(s->palette,0,sizeof(s->palette));
    lcd_set_pixel_format(lcd,LCD_PIXEL_FORMAT_RGB888); /* serial RAM read unsupported; writes use custom decoder */
    eps_update(lcd);
    lcd_set_window_x1(lcd,0);lcd_set_window_x2(lcd,103);
    lcd_set_window_y1(lcd,0);lcd_set_window_y2(lcd,83);
    lcd_set_x(lcd,0);lcd_set_y(lcd,0);
}
static int eps_cmd(LCDState *lcd,uint32_t cmd) {
    S1D15G14State *s=S1D15G14(lcd);
    if(s->ram_words12)eps_report(s);
    switch(cmd) {
    case 0x01:eps_reset(lcd);return 0;
    case 0x10:s->sleeping=true;eps_update(lcd);return 0;
    case 0x11:s->sleeping=false;eps_update(lcd);return 0;
    case 0x28:s->display=false;eps_update(lcd);return 0;
    case 0x29:s->display=true;eps_update(lcd);return 0;
    case 0x2a:case 0x2b:case 0x30:case 0xba:return 2;
    case 0x2c:
        lcd_set_x(lcd,lcd->window.x1);lcd_set_y(lcd,lcd->window.y1);
        lcd_set_ram_mode(lcd,true);return 0;
    case 0x2d:return 20;
    case 0x33:return 3;
    case 0x25:case 0x36:case 0x37:case 0x3a:case 0xb2:case 0xb5:
    case 0xb9:case 0xbd:case 0xbe:return 1;
    case 0xb3:case 0xb4:return 15;
    case 0xb6:return 7;
    case 0xb7:return 14;
    case 0:case 2:case 3:case 4:case 9:case 0x12:case 0x13:case 0x20:
    case 0x21:case 0x22:case 0x23:case 0x2e:case 0x34:case 0x35:
    case 0x38:case 0x39:case 0xde:case 0xaa:case 0xc6:case 0xda:case 0xdb:
    case 0xdc:case 0xb8:return 0;
    default:qemu_log_mask(LOG_UNIMP,"s1d15g14: unknown command %02x\n",cmd);return -1;
    }
}
static void eps_params(LCDState *lcd,uint32_t cmd,const uint32_t *p,uint32_t count) {
    S1D15G14State *s=S1D15G14(lcd);
    switch(cmd) {
    case 0x2a:lcd_set_window_x1(lcd,p[0]);lcd_set_window_x2(lcd,p[1]);break;
    case 0x2b:lcd_set_window_y1(lcd,p[0]);lcd_set_window_y2(lcd,p[1]);break;
    case 0x2d:for(unsigned i=0;i<20;i++)s->palette[i]=p[i]&15;break;
    case 0x36:s->madctl=p[0];eps_update(lcd);break;
    case 0x3a:if((p[0]&7)==2||(p[0]&7)==3)s->format=p[0]&7;break;
    }
}
static void eps_realize(LCDState *lcd,Error **errp) {
    lcd->write_ram_bytes=eps_write_bytes;
}
static void eps_class_init(ObjectClass *oc,const void *unused) {
    LCDClass *k=LCD_CLASS(oc);
    k->geometry=&geometry;k->cmd_width=1;k->param_width=1;
    k->on_cmd=eps_cmd;k->on_cmd_with_params=eps_params;k->on_framed_ram_word=eps_framed_ram_word;k->reset=eps_reset;k->realize=eps_realize;
}
static const TypeInfo eps_type={
    .name=TYPE_S1D15G14,.parent=TYPE_LCD,
    .instance_size=sizeof(S1D15G14State),.class_init=eps_class_init,
};
static void eps_register_types(void){type_register_static(&eps_type);}
type_init(eps_register_types)
