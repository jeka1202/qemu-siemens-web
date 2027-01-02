/* SPDX-License-Identifier: MIT */
/* Exercise the actual built native ACS implementation with only synthetic
 * values from the documented egold-dev 1fbfd7e6 disabled-unit test. */
#include <assert.h>
#include <stdio.h>
#include <pmb7850_dsp.c> /* explicitly use the patched QEMU source include path */

static unsigned observations[3];
static void observe(void *opaque,unsigned event){
    (void)opaque;
    assert(event<3);
    observations[event]++;
}
static void run(bool measured){
    static PMB7850DSP s;
    static uint16_t p[PMB7850_PROM_WORDS],d[PMB7850_DROM_WORDS];
    const uint16_t inputs[2][4]={{0x0100,0x0200,0x0010,0x0005},{0,0,0x0100,0x0200}};
    const uint16_t expected[4]={0x0020,0x0020,0x1234,0x0040};
    uint16_t value=0;
    memset(observations,0,sizeof(observations));
    pmb7850_dsp_init(&s,p,d,0xa030,NULL,NULL,NULL);
    s.measured_acs_disable=measured;
    s.acs_disable_observe=observe;
    assert(peripheral_write(&s,0xe540,3));
    assert(peripheral_write(&s,0xe548,0x1234));
    assert(peripheral_write(&s,0xe549,0x0040));
    assert(peripheral_write(&s,0xe54a,4));
    assert(peripheral_write(&s,0xe54b,0x20));
    assert(peripheral_write(&s,0xe54c,0x10));
    assert(peripheral_write(&s,0xe540,2));
    assert(peripheral_write(&s,0xe54b,0x55));
    assert(peripheral_read(&s,0xe54b,&value));
    assert(value==(measured?0x20:0x55));
    for(unsigned n=0;n<2;n++){
        for(unsigned port=0;port<4;port++)assert(ext_write(&s,port,inputs[n][port]));
        for(unsigned port=0;port<4;port++){
            bool ok=ext_read(&s,port,&value);
            if(measured){assert(ok);assert(value==expected[port]);}
            else if(port<2)assert(!ok);
            else {assert(ok);assert(value==expected[port]);}
        }
    }
    assert(observations[0]==1&&observations[1]==8&&observations[2]==4);
    if(measured){
        assert(s.acs_path[0]==0x20&&s.acs_path[1]==0x10);
        assert(s.acs_metric_b==4&&s.acs_in[0]==0&&s.acs_in[1]==0);
    }
    printf("Synthetic ACS disabled retention candidate=%u: passed (register, external inputs, output and category counts)\n",(unsigned)measured);
}
int main(void){run(false);run(true);return 0;}
