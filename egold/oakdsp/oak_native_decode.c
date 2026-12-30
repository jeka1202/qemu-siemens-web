/* SPDX-License-Identifier: MIT */
#include "oak_native.h"
#include <string.h>
#include <stddef.h>
#include "oak_native_names.inc"

static const OakEncoded encodings[65536]={
#include "oak_native_decode.inc"
};

static int32_t sx16(uint16_t v) { return v&0x8000 ? (int32_t)v-65536 : v; }

OakResult oak_decode(uint16_t pc,uint16_t first,bool have_second,
                     uint16_t second,OakInstruction *out)
{
    const OakEncoded *e=&encodings[first];
    if (!e->form) return OAK_UNRECOGNIZED;
    if (e->words==2&&!have_second) return OAK_TRUNCATED;
    memset(out,0,sizeof(*out));
    out->form=e->form;out->op=e->op;out->cond=e->cond;
    out->context=e->context;out->words=e->words;
    out->cycles=e->cycles;out->nargs=e->nargs;
    for (unsigned i=0;i<e->nargs;i++) {
        const OakEncodedOperand *src=&e->args[i];
        OakOperand *dst=&out->args[i];
        dst->kind=src->kind;dst->reg=src->reg;dst->mode=src->mode;
        uint16_t value=src->value;
        if(src->flags&2) value=second;
        if(src->flags&4) value=(uint16_t)(value+pc);
        dst->value=(src->flags&1)?sx16(value):value;
    }
    return OAK_OK;
}

const char *oak_form_name(unsigned n){return n<sizeof(oak_form_names)/sizeof(*oak_form_names)&&oak_form_names[n]?oak_form_names[n]:"unknown";}
const char *oak_reg_name(unsigned n){return n<sizeof(oak_reg_names)/sizeof(*oak_reg_names)&&oak_reg_names[n]?oak_reg_names[n]:"unknown";}
const char *oak_kind_name(unsigned n){return n<sizeof(oak_kind_names)/sizeof(*oak_kind_names)&&oak_kind_names[n]?oak_kind_names[n]:"unknown";}
