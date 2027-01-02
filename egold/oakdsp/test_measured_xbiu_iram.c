/* SPDX-License-Identifier: MIT */
/* Independent synthetic MCU memory and time, actual native XBIU source. */
#include <assert.h>
#include <stdio.h>
#include <pmb7850_dsp.c>
static int64_t ns,deadline;
static unsigned accesses,events[5];
static int64_t now(void *o){(void)o;return ns;}
static void schedule(void *o,int64_t d){(void)o;deadline=d;}
static void observe(void *o,unsigned e){(void)o;assert(e<5);events[e]++;}
static bool transfer(void *o,uint32_t a,unsigned i,uint16_t *v){
    (void)o;assert(i==3);
    accesses++;*v=a==0xf600?0x5678:0x4321;return true;
}
static void run(bool measured){
    static PMB7850DSP s;
    static uint16_t p[PMB7850_PROM_WORDS],d[PMB7850_DROM_WORDS];
    uint16_t v=0;
    ns=1000;deadline=0;accesses=0;memset(events,0,sizeof(events));
    pmb7850_dsp_init(&s,p,d,0xa030,NULL,NULL,NULL);
    s.measured_xbiu_iram=measured;s.xbiu_now_ns=now;s.xbiu_schedule=schedule;
    s.xbiu_observe=observe;s.mcu_transfer=transfer;
    assert(peripheral_write(&s,0xe591,0xf600));
    assert(peripheral_write(&s,0xe592,0));
    assert(peripheral_write(&s,0xe593,0x1234));
    assert(peripheral_write(&s,0xe590,7));
    assert(peripheral_read(&s,0xe590,&v));
    assert((v&1)==(measured?1:0));
    assert(accesses==(measured?0:1));
    assert(peripheral_read(&s,0xe593,&v));
    assert(v==(measured?0x1234:0x5678));
    if(measured){
        assert(deadline==1600);
        ns=1599;assert(peripheral_read(&s,0xe590,&v)&&(v&1));
        assert(accesses==0);
        ns=1600;pmb7850_dsp_xbiu_update(&s);
        assert(peripheral_read(&s,0xe590,&v)&&!(v&1));
        assert(peripheral_read(&s,0xe593,&v)&&v==0x5678);
        assert(events[2]==2&&events[3]==1);
    }
    assert(accesses==1&&events[0]==1&&events[1]>=1);
    assert(peripheral_write(&s,0xe591,0xe800));
    assert(peripheral_write(&s,0xe590,7));
    assert(peripheral_read(&s,0xe590,&v)&&!(v&1));
    assert(peripheral_read(&s,0xe593,&v)&&v==0x4321);
    assert(accesses==2&&events[0]==1);
    if(measured){
        ns=2000;assert(peripheral_write(&s,0xe591,0xf600));
        assert(peripheral_write(&s,0xe590,7));
        pmb7850_dsp_reset(&s);
        ns=2600;pmb7850_dsp_xbiu_update(&s);
        assert(accesses==2&&!s.xbiu_pending);
    }
    printf("Synthetic XBIU IRAM timing candidate=%u: passed, 600ns busy and unaffected other access\n",(unsigned)measured);
}
int main(void){run(false);run(true);return 0;}
