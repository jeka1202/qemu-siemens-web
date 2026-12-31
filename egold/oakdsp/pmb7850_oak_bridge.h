/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Experimental native Oak host bridge. Not a verified PMB7850 memory map.
 * Enabled only with an explicit executable image and configured DSP word
 * addresses. No invented ROM, status bits, or command completions.
 */
#ifndef PMB7850_OAK_BRIDGE_H
#define PMB7850_OAK_BRIDGE_H
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "system/memory.h"
#include "oak_native.h"
#include "pmb7850_dsp.h"
#include "qemu/timer.h"

typedef struct Pmb7850OakBridge {
    char *program_path;
    char *data_path;
    uint32_t program_base, data_base, shared_base, entry, step_limit;
    MemoryRegion *shared;
    uint16_t *program, *data, *initial_data;
    size_t program_words, data_words;
    OakCPU cpu;
    bool enabled, failed, mask_rom, startup_reported, running;
    int64_t last_module_ns;
    uint64_t module_remainder,run_calls;
    unsigned last_state;
    PMB7850DSP *real;
    QEMUTimer *timer;
    uint16_t control, clock_req;
} Pmb7850OakBridge;

bool pmb7850_oak_realize(Pmb7850OakBridge *,Error **);
void pmb7850_oak_reset(Pmb7850OakBridge *);
void pmb7850_oak_run(Pmb7850OakBridge *);
void pmb7850_tpu_set_mailbox(Object *,Object *);
void pmb7850_mailbox_tpu_event(Object *,unsigned,bool);
void pmb7850_oak_tpu_event(Pmb7850OakBridge *,unsigned,bool);
void pmb7850_oak_pulse(Pmb7850OakBridge *,uint16_t);
void pmb7850_oak_control_write(Pmb7850OakBridge *,uint16_t);
void pmb7850_oak_clock_req_write(Pmb7850OakBridge *,uint16_t);
uint16_t pmb7850_oak_shared_read(Pmb7850OakBridge *,uint16_t);
void pmb7850_oak_shared_write(Pmb7850OakBridge *,uint16_t,uint16_t);
void pmb7850_mailbox_set_shared(Object *,MemoryRegion *);
#endif
