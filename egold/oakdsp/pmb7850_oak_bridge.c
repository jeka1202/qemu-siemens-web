/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "pmb7850_oak_bridge.h"
#include "qemu/log.h"
#include "qemu/bswap.h"

#define SHARED_WORDS 512

static bool load_words(const char *path,uint32_t base,uint16_t **words,size_t *count,Error **errp)
{
    g_autofree char *buf=NULL;
    gsize bytes=0;
    GError *error=NULL;
    if(!g_file_get_contents(path,&buf,&bytes,&error)) {
        error_setg(errp,"cannot read explicit Oak image: %s",error->message);
        g_error_free(error);return false;
    }
    if(!bytes||bytes%2||base>=0x10000||bytes/2>0x10000-base) {
        error_setg(errp,"invalid Oak 16-bit word image geometry");
        return false;
    }
    *count=bytes/2;
    *words=g_new(uint16_t,*count);
    for(size_t i=0;i<*count;i++)(*words)[i]=lduw_le_p(buf+2*i);
    return true;
}
uint16_t pmb7850_oak_shared_read(Pmb7850OakBridge *s,uint16_t offset)
{
    assert(s->shared&&offset<SHARED_WORDS);
    return lduw_le_p((uint8_t *)memory_region_get_ram_ptr(s->shared)+offset*2);
}
void pmb7850_oak_shared_write(Pmb7850OakBridge *s,uint16_t offset,uint16_t v)
{
    assert(s->shared&&offset<SHARED_WORDS);
    stw_le_p((uint8_t *)memory_region_get_ram_ptr(s->shared)+offset*2,v);
    memory_region_flush_rom_device(s->shared,offset*2,2);
}
static bool within(uint16_t a,uint32_t base,size_t count)
{
    return a>=base&&(size_t)(a-base)<count;
}
static bool read_program(void *opaque,uint16_t a,uint16_t *v)
{
    Pmb7850OakBridge *s=opaque;
    if(!within(a,s->program_base,s->program_words))return false;
    *v=s->program[a-s->program_base];return true;
}
static bool read_data(void *opaque,uint16_t a,uint16_t *v)
{
    Pmb7850OakBridge *s=opaque;
    if(within(a,s->shared_base,SHARED_WORDS)) {
        *v=pmb7850_oak_shared_read(s,a-s->shared_base);return true;
    }
    if(!within(a,s->data_base,s->data_words))return false;
    *v=s->data[a-s->data_base];return true;
}
static bool write_data(void *opaque,uint16_t a,uint16_t v)
{
    Pmb7850OakBridge *s=opaque;
    if(within(a,s->shared_base,SHARED_WORDS)) {
        pmb7850_oak_shared_write(s,a-s->shared_base,v);return true;
    }
    if(!within(a,s->data_base,s->data_words))return false;
    s->data[a-s->data_base]=v;return true;
}
void pmb7850_oak_reset(Pmb7850OakBridge *s)
{
    if(!s->enabled)return;
    OakBus bus={s,read_program,read_data,NULL,write_data};
    oak_init(&s->cpu,&bus);
    s->cpu.pc=s->entry;
    if(s->data_words)memcpy(s->data,s->initial_data,s->data_words*2);
    s->failed=false;
}
bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)
{
    if(!s->program_path||!s->program_path[0])return true;
    if(!s->shared||memory_region_size(s->shared)!=SHARED_WORDS*2||
       s->shared_base>0x10000-SHARED_WORDS||!s->step_limit||s->step_limit>100000||s->entry>0xffff) {
        error_setg(errp,"explicit Oak mode requires a 512-word shared region, valid DSP base/entry and bounded steps");
        return false;
    }
    if(!load_words(s->program_path,s->program_base,&s->program,&s->program_words,errp))return false;
    if(!within(s->entry,s->program_base,s->program_words)) {
        error_setg(errp,"Oak entry is outside supplied program");return false;
    }
    if(s->data_path&&s->data_path[0]) {
        if(!load_words(s->data_path,s->data_base,&s->initial_data,&s->data_words,errp))return false;
        if(s->data_base<s->shared_base+SHARED_WORDS&&s->shared_base<s->data_base+s->data_words) {
            error_setg(errp,"Oak local data overlaps shared memory");return false;
        }
        s->data=g_new(uint16_t,s->data_words);
    }
    s->enabled=true;pmb7850_oak_reset(s);return true;
}
void pmb7850_oak_run(Pmb7850OakBridge *s)
{
    if(!s->enabled||s->failed)return;
    /* Explicit cooperative execution budget on a host pulse, not physical
     * clock/IRQ behavior. Running past unmapped or unsupported code faults.
     * A budget boundary does not assert DONE, READY, or invent a response. */
    for(uint32_t n=0;n<s->step_limit;n++) {
        OakResult r=oak_step(&s->cpu);
        if(r!=OAK_OK) {
            s->failed=true;
            qemu_log_mask(LOG_UNIMP,"experimental Oak halted: execution result %u\n",(unsigned)r);
            break;
        }
    }
}
