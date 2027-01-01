/* SPDX-License-Identifier: MIT */
#ifndef OAK_NATIVE_H
#define OAK_NATIVE_H
#include <stdbool.h>
#include <stdint.h>
#include "oak_native_ids.h"

typedef struct OakEncodedOperand {
    uint8_t kind, reg, mode, flags;
    uint16_t value;
} OakEncodedOperand;
typedef struct OakEncoded {
    uint8_t form, op, cond, context, words, cycles, nargs;
    OakEncodedOperand args[4];
} OakEncoded;
typedef struct OakOperand {
    uint8_t kind, reg, mode;
    int32_t value;
} OakOperand;
typedef struct OakInstruction {
    uint8_t form, op, cond, context, words, cycles, nargs;
    OakOperand args[4];
} OakInstruction;

typedef enum OakResult {
    OAK_OK=0, OAK_UNRECOGNIZED, OAK_TRUNCATED, OAK_UNSUPPORTED, OAK_MEMORY_FAULT
} OakResult;
const char *oak_form_name(unsigned);
const char *oak_reg_name(unsigned);
const char *oak_kind_name(unsigned);
OakResult oak_decode(uint16_t pc, uint16_t first, bool have_second,
                     uint16_t second, OakInstruction *out);

typedef bool (*OakRead)(void *,uint16_t,uint16_t *);
typedef bool (*OakWrite)(void *,uint16_t,uint16_t);
typedef struct OakBus {
    void *opaque;
    OakRead program_read, data_read;
    OakWrite program_write, data_write;
    OakRead ext_read;
    OakWrite ext_write;
} OakBus;
typedef struct OakBlock {
    uint16_t first,last;
    uint32_t remaining;
} OakBlock;
typedef struct OakIrqLoop {
    uint16_t repeat_pc,lc_latch;
    uint32_t repeat_remaining;
    uint8_t block_depth;
    OakBlock blocks[4];
} OakIrqLoop;
typedef struct OakCPU {
    uint16_t pc, st0, st1, st2,st1_fixed,st2_fixed,icr_fixed;
    uint16_t reg[OAK_REG_PAGE+1];
    uint64_t acc[4]; /* A0,A1,B0,B1; 36 bits. */
    uint32_t product;
    bool product_unsigned;
    uint16_t icr, repeat_pc, delay_pc,lc_latch,dvm,trap_sp;
    uint16_t alternate[4];
    uint8_t block_depth, delay_slots;
    uint32_t repeat_remaining;
    OakBlock blocks[4];
    OakIrqLoop irq_loop[4];
    uint16_t irq_sp[4], shadow_st0,shadow_st1,shadow_st2;
    uint8_t irq_depth,shadow_page,shadow_owner;
    /* Optional AT75C Table 14 timing hypothesis; default off. */
    bool irq_write_delay_candidate;
    uint8_t irq_write_delay_mask;
    uint64_t irq_write_delay_armed,irq_write_delay_blocked;
    bool irq_context[4],shadow_valid,delay_return,delay_irq_return,trap_active,delay_trap_return;
    uint64_t cycles;
    OakBus bus;
} OakCPU;
void oak_init(OakCPU *,const OakBus *);
OakResult oak_step(OakCPU *);
OakResult oak_accept_irq(OakCPU *,unsigned,bool *);
#endif
