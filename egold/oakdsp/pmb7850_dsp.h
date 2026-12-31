/* SPDX-License-Identifier: MIT */
/* Measured PMB7850 A030 memory and basic synchronization model.
 * Source: hwdb a928063a5, egold-dev f9381964 (physical C60, ROM 1203).
 * No ROM data or handset-specific identifiers embedded here.
 */
#ifndef PMB7850_DSP_H
#define PMB7850_DSP_H
#include "oak_native.h"
#include <stddef.h>
#define PMB7850_PRAM_WORDS 0x1000u
#define PMB7850_PROM_WORDS 0xf000u
#define PMB7850_XRAM_WORDS 0x3c00u
#define PMB7850_DROM_WORDS 0x9000u
#define PMB7850_YRAM_WORDS 0x0800u
#define PMB7850_SHARED_WORDS 0x0200u
#define PMB7850_SHARED_BASE 0xe000u

typedef struct PMB7850DSP {
    OakCPU cpu;
    const uint16_t *prom,*drom;
    uint16_t pram[PMB7850_PRAM_WORDS],xram[PMB7850_XRAM_WORDS],yram[PMB7850_YRAM_WORDS];
    uint16_t flags, irq_flags[3], irq_enable[3], debug;
    uint16_t hardware_id,tomcu;
    uint64_t instructions,pram_instructions,program_writes,shared_writes,host_pulses,irq_entries;
    uint16_t mod_ram[512],cipher_ram[64];
    uint16_t tmr1_ctrl,tmr1_cnt,tmr1_int[2],tmr2_ctrl,tmr2_cnt,tmr2_max;
    uint16_t mod_regs[8],bb_regs[12],ciph_regs[8],afe_regs[3],i2s_ctrl;
    uint16_t i2s_samples[2][32];uint8_t i2s_wr[2],i2s_rd[2];
    uint16_t acs_ctrl,acs_in[4],acs_out[2],acs_metric_b,acs_path[2];
    uint16_t xbiu_ctrl,xbiu_low,xbiu_high,xbiu_data;
    uint32_t timer1_phase,timer2_phase,mod_phase,i2s_phase,afe_phase;
    uint16_t mod_position;
    uint32_t bb_phase;
    uint8_t bb_window;
    bool bb_enable,bb_active,mod_tx;
    uint8_t clock_requests;
    bool (*mcu_transfer)(void *,uint32_t,unsigned,uint16_t *);
    void *mcu_opaque;
    uint16_t sem_owner[2],sem_wait[2];
    bool stopped;
    void (*host_irq)(void *,unsigned);
    void *host_irq_opaque;
    OakRead shared_read;
    OakWrite shared_write;
    void *shared_opaque;
} PMB7850DSP;

void pmb7850_dsp_init(PMB7850DSP *, const uint16_t *,const uint16_t *,uint16_t,
                     OakRead,OakWrite,void *);
void pmb7850_dsp_reset(PMB7850DSP *);
void pmb7850_dsp_mcu_set_flags(PMB7850DSP *,uint16_t);
void pmb7850_dsp_mcu_clear_flags(PMB7850DSP *,uint16_t);
void pmb7850_dsp_mcu_pulse(PMB7850DSP *,unsigned);
void pmb7850_dsp_sem_request(PMB7850DSP *,unsigned,uint16_t);
void pmb7850_dsp_sem_release(PMB7850DSP *,unsigned,uint16_t);
uint16_t pmb7850_dsp_sem_status(const PMB7850DSP *,unsigned);
OakResult pmb7850_dsp_step(PMB7850DSP *);
void pmb7850_dsp_tpu_event(PMB7850DSP *,unsigned,bool);
void pmb7850_dsp_advance_modules(PMB7850DSP *,uint64_t);
#endif
