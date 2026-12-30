/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "pmb7850_oak_bridge.h"
#include "qemu/log.h"
#include "qemu/bswap.h"

#define SHARED_WORDS 512

static bool load_words(const char *path,uint32_t base,uint16_t **words,size_t *count,const char *expected_hash,Error **errp)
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
    if(expected_hash) {
        g_autofree char *digest=g_compute_checksum_for_data(G_CHECKSUM_SHA256,(const guchar *)buf,bytes);
        if(g_strcmp0(digest,expected_hash)) {
            error_setg(errp,"Mask ROM 1203 image hash mismatch");return false;
        }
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
static bool real_shared_read(void *opaque,uint16_t offset,uint16_t *v)
{
    if(offset>=SHARED_WORDS)return false;
    *v=pmb7850_oak_shared_read(opaque,offset);return true;
}
static bool real_shared_write(void *opaque,uint16_t offset,uint16_t v)
{
    if(offset>=SHARED_WORDS)return false;
    pmb7850_oak_shared_write(opaque,offset,v);return true;
}
static void run_timer(void *opaque){pmb7850_oak_run(opaque);}
void pmb7850_oak_reset(Pmb7850OakBridge *s)
{
    if(!s->enabled)return;
    if(s->real) {
        if(s->timer)timer_del(s->timer);
        pmb7850_dsp_reset(s->real);
        s->control=0;s->clock_req=0;s->failed=false;s->startup_reported=false;
        return;
    }
    OakBus bus={s,read_program,read_data,NULL,write_data};
    oak_init(&s->cpu,&bus);
    s->cpu.pc=s->entry;
    if(s->data_words)memcpy(s->data,s->initial_data,s->data_words*2);
    s->failed=false;
}
bool pmb7850_oak_realize(Pmb7850OakBridge *s,Error **errp)
{
    if(s->mask_rom) {
        if(!s->program_path||!s->program_path[0]||!s->data_path||!s->data_path[0]||
           !s->shared||memory_region_size(s->shared)!=SHARED_WORDS*2) {
            error_setg(errp,"Mask ROM mode requires explicit program/data ROMs and measured shared RAM");return false;
        }
        s->program_base=0x1000;s->data_base=0x4000;s->shared_base=0xe000;s->entry=0;
        if(!load_words(s->program_path,s->program_base,&s->program,&s->program_words,
                       "736ece25891fad222448a6f87a92d519e4ee12cb96ec16da35367aaa44247dff",errp))return false;
        if(!load_words(s->data_path,s->data_base,&s->initial_data,&s->data_words,
                       "f00567f7ce5b1400ea65d83c0fd74fe5562e8528a4a135ec27f34d532db05aa1",errp))return false;
        if(s->program_words!=PMB7850_PROM_WORDS||s->data_words!=PMB7850_DROM_WORDS||
           !s->step_limit||s->step_limit>100000) {
            error_setg(errp,"invalid measured Mask ROM dimensions or step limit");return false;
        }
        s->real=g_new0(PMB7850DSP,1);
        pmb7850_dsp_init(s->real,s->program,s->initial_data,0xa030,real_shared_read,real_shared_write,s);
        s->timer=timer_new_ns(QEMU_CLOCK_VIRTUAL,run_timer,s);
        s->enabled=true;pmb7850_oak_reset(s);
        return true;
    }
    if(!s->program_path||!s->program_path[0])return true;
    if(!s->shared||memory_region_size(s->shared)!=SHARED_WORDS*2||
       s->shared_base>0x10000-SHARED_WORDS||!s->step_limit||s->step_limit>100000||s->entry>0xffff) {
        error_setg(errp,"explicit Oak mode requires a 512-word shared region, valid DSP base/entry and bounded steps");
        return false;
    }
    if(!load_words(s->program_path,s->program_base,&s->program,&s->program_words,NULL,errp))return false;
    if(!within(s->entry,s->program_base,s->program_words)) {
        error_setg(errp,"Oak entry is outside supplied program");return false;
    }
    if(s->data_path&&s->data_path[0]) {
        if(!load_words(s->data_path,s->data_base,&s->initial_data,&s->data_words,NULL,errp))return false;
        if(s->data_base<s->shared_base+SHARED_WORDS&&s->shared_base<s->data_base+s->data_words) {
            error_setg(errp,"Oak local data overlaps shared memory");return false;
        }
        s->data=g_new(uint16_t,s->data_words);
    }
    s->enabled=true;pmb7850_oak_reset(s);return true;
}
static void report_halt(Pmb7850OakBridge *s,OakResult result)
{
    const OakCPU *cpu=&s->real->cpu;
    OakInstruction i={0};
    uint16_t a,b;
    OakResult decoded=OAK_MEMORY_FAULT;
    if(cpu->bus.program_read(cpu->bus.opaque,cpu->pc,&a)) {
        decoded=oak_decode(cpu->pc,a,false,0,&i);
        if(decoded==OAK_TRUNCATED&&cpu->bus.program_read(cpu->bus.opaque,(uint16_t)(cpu->pc+1),&b))
            decoded=oak_decode(cpu->pc,a,true,b,&i);
    }
    /* Only opcode category and generic register/operand class, not opcode
     * words, guest literals, addresses or data. PRAM may be guest-loaded. */
    if(decoded==OAK_OK)
        qemu_log_mask(LOG_GUEST_ERROR,"Mask ROM DSP halted pc=%04x result=%u op=%s form=%s a0=%s/%s a1=%s/%s a2=%s/%s\n",
            cpu->pc,(unsigned)result,oak_form_name(i.op),oak_form_name(i.form),
            oak_kind_name(i.args[0].kind),oak_reg_name(i.args[0].reg),
            oak_kind_name(i.args[1].kind),oak_reg_name(i.args[1].reg),
            oak_kind_name(i.args[2].kind),oak_reg_name(i.args[2].reg));
    else
        qemu_log_mask(LOG_GUEST_ERROR,"Mask ROM DSP halted pc=%04x result=%u op=unknown form=unknown a0=none/none a1=none/none a2=none/none\n",cpu->pc,(unsigned)result);
}
void pmb7850_oak_run(Pmb7850OakBridge *s)
{
    if(!s->enabled||s->failed)return;
    if(s->real) {
        if(s->control&1)return;
        uint64_t start=s->real->cpu.cycles;
        for(uint32_t n=0;n<s->step_limit;n++) {
            /* Exact 1203 ROM known idle-poll loop. Only park with no
             * incoming interrupt: the actual code executes every command. */
            if(s->real->stopped||(s->real->cpu.pc==0x104c&&!(s->real->irq_flags[0]&1))) {
                if(!s->real->stopped&&!s->startup_reported) {
                    s->startup_reported=true;
                    qemu_log_mask(LOG_GUEST_ERROR,"mask-rom-dsp: startup complete\n");
                }
                if(s->timer)timer_del(s->timer);
                return;
            }
            OakResult r=pmb7850_dsp_step(s->real);
            if(r!=OAK_OK) {
                s->failed=true;
                report_halt(s,r);
                return;
            }
        }
        /* Nominal clock budget, not a precise multi-clock PMB7850 model. */
        uint64_t cycles=s->real->cpu.cycles-start;
        uint64_t hz=(s->control&0x8000)?39000000:78000000;
        int64_t ns=MAX(1,(cycles*1000000000ULL+hz-1)/hz);
        timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+ns);
        return;
    }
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

void pmb7850_oak_pulse(Pmb7850OakBridge *s,uint16_t rising)
{
    if(!s->real)return;
    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);
    if(rising&15)pmb7850_oak_run(s);
}
void pmb7850_oak_control_write(Pmb7850OakBridge *s,uint16_t v)
{
    if(!s->real)return;
    bool held=s->control&1;
    if(!held&&(v&1))pmb7850_oak_reset(s);
    s->control=v&0x8001;
    if(held&&!(v&1))pmb7850_oak_run(s);
}
