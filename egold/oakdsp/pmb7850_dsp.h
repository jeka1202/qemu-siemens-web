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
#endif
