/* SPDX-License-Identifier: MIT */
/* Passive observation does not change I2S model state; synthetic values only. */
#include <assert.h>
#include <stdio.h>
#include <pmb7850_dsp.c>
static unsigned events[7];
static void observe(void *o,unsigned e){(void)o;assert(e<7);events[e]++;}
int main(void){
    static PMB7850DSP s;
    static uint16_t p[PMB7850_PROM_WORDS],d[PMB7850_DROM_WORDS];
    uint16_t v=0;
    pmb7850_dsp_init(&s,p,d,0xa030,NULL,NULL,NULL);
    s.i2s_observe=observe;
    assert(peripheral_write(&s,0xe562,0));
    assert(peripheral_write(&s,0xe560,0x1234));
    assert(peripheral_write(&s,0xe561,0x5678));
    assert(peripheral_write(&s,0xe562,3));
    assert(peripheral_read(&s,0xe562,&v)&&v==3);
    pmb7850_dsp_advance_modules(&s,3264);
    for(unsigned n=0;n<7;n++)assert(events[n]==1);
    assert(s.i2s_rd[0]==1&&s.i2s_rd[1]==1&&(s.irq_flags[0]&0x4000));
    puts("Synthetic I2S activity categories: all seven observed; legacy model unchanged");
    return 0;
}
