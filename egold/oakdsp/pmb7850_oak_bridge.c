/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "pmb7850_oak_bridge.h"
#include "qemu/log.h"
#include "qemu/bswap.h"
#include "system/address-spaces.h"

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
static bool real_mcu_transfer(void *opaque,uint32_t address,unsigned instruction,uint16_t *data)
{
    Pmb7850OakBridge *s=opaque;
    uint8_t buf[2];
    if(address>0xfffffe||address&1)return false;
    /* Self-reset while executing this callback is not modeled. */
    if(instruction!=3&&address==0xefe0&&s->running)return false;
    if(instruction==3) {
        if(address_space_read(&address_space_memory,address,MEMTXATTRS_UNSPECIFIED,buf,2)!=MEMTX_OK)return false;
        *data=lduw_le_p(buf);return true;
    }
    if(instruction==1||instruction==2) {
        /* Measured PMB7850 byte-write instruction writes the whole word. */
        stw_le_p(buf,*data);
        return address_space_write(&address_space_memory,address,MEMTXATTRS_UNSPECIFIED,buf,2)==MEMTX_OK;
    }
    return false;
}
static uint64_t real_clock(Pmb7850OakBridge *s,bool module)
{
    uint16_t clk=0;
    real_mcu_transfer(s,0xefd0,3,&clk);
    /* Oscillator 26 MHz measured after reset; PLL selection assumes
     * 78 MHz nominal. With DIV2, measured core/2 and modules*2/3. */
    uint64_t base=(clk&3)==3?78000000:26000000;
    if(s->control&0x8000)return module?base*2/3:base/2;
    return base;
}
static void advance_clock(Pmb7850OakBridge *s)
{
    int64_t now=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    uint64_t elapsed=now>s->last_module_ns?(uint64_t)(now-s->last_module_ns):0;
    s->last_module_ns=now;
    /* Bound each addition against pathological pauses. Normal timer
     * intervals below 100us are used while a peripheral is active. */
    if(elapsed>1000000000ULL)elapsed=1000000000ULL;
    uint64_t total=elapsed*real_clock(s,true)+s->module_remainder;
    s->module_remainder=total%1000000000ULL;
    s->real->clock_requests=s->clock_req;
    pmb7850_dsp_advance_modules(s->real,total/1000000000ULL);
}
static bool modules_running(Pmb7850OakBridge *s)
{
    PMB7850DSP *r=s->real;
    return (r->tmr1_ctrl&4)||(r->tmr2_ctrl&1)||(r->mod_regs[1]&1)||
           (r->i2s_ctrl&3)==3||r->bb_active||((s->clock_req&1)&&!(r->afe_regs[2]&1));
}
static void run_timer(void *opaque){pmb7850_oak_run(opaque);}
void pmb7850_oak_reset(Pmb7850OakBridge *s)
{
    if(!s->enabled)return;
    if(s->real) {
        if(s->timer)timer_del(s->timer);
        pmb7850_dsp_reset(s->real);
        s->real->cpu.irq_write_delay_candidate=g_strcmp0(g_getenv("EGOLD_OAK_IRQ_WRITE_DELAY"),"1")==0;
        if(s->real->cpu.irq_write_delay_candidate)
            qemu_log_mask(LOG_GUEST_ERROR,"egold-oak-irq-write-delay ns=%" PRId64 " armed=0 blocked=0\n",qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
        s->control=0;s->clock_req=0;s->failed=false;s->startup_reported=false;s->running=false;
        s->last_module_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);s->module_remainder=0;
        s->run_calls=0;s->last_state=0;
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
        s->real->mcu_transfer=real_mcu_transfer;s->real->mcu_opaque=s;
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
/* A parked ROM poll must not swallow a pending enabled non-mailbox IRQ.
 * The measured C60 interrupt test establishes that enabling a pending
 * request delivers it; a core mask remains handled by oak_accept_irq. */
static unsigned pending_groups(const PMB7850DSP *d)
{
    unsigned n=0;
    for(unsigned i=0;i<3;i++)if(d->irq_flags[i]&d->irq_enable[i])n++;
    return n;
}
static bool rom_wait(const PMB7850DSP *d)
{
    return d->cpu.pc==0x104c&&!(d->irq_flags[0]&1)&&!pending_groups(d);
}
static void report_snapshot(Pmb7850OakBridge *s,bool force)
{
    if(!s->real)return;
    PMB7850DSP *d=s->real;
    unsigned state=s->failed?4:d->stopped?3:
        rom_wait(d)?2:1;
    static const char *names[]={"unknown","active","wait","idle","fault"};
    uint64_t calls=s->run_calls;
    if(force||calls<=16||(calls&&(calls&(calls-1))==0)||state!=s->last_state){
        qemu_log_mask(LOG_GUEST_ERROR,
            "mask-rom-dsp: snapshot state=%s calls=%" PRIu64 " instr=%" PRIu64
            " pram=%" PRIu64 " pw=%" PRIu64 " sw=%" PRIu64 " pulses=%" PRIu64 " irq=%" PRIu64
            " ns=%" PRId64 " enabled_groups=%u\n",
            names[state],calls,d->instructions,d->pram_instructions,d->program_writes,
            d->shared_writes,d->host_pulses,d->irq_entries,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),pending_groups(d));
        if(d->cpu.irq_write_delay_candidate)
            qemu_log_mask(LOG_GUEST_ERROR,"egold-oak-irq-write-delay ns=%" PRId64 " armed=%" PRIu64 " blocked=%" PRIu64 "\n",
                qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL),d->cpu.irq_write_delay_armed,d->cpu.irq_write_delay_blocked);
    }
    s->last_state=state;
}
void pmb7850_oak_run(Pmb7850OakBridge *s)
{
    if(!s->enabled||s->failed||s->running)return;
    if(s->real) {
        if(s->control&1)return;
        s->running=true;s->run_calls++;
        advance_clock(s);
        for(unsigned n=0;n<3;n++)if(s->real->irq_flags[n]&s->real->irq_enable[n])s->real->stopped=false;
        uint64_t start=s->real->cpu.cycles;
        for(uint32_t n=0;n<s->step_limit;n++) {
            /* Exact 1203 ROM known idle-poll loop. Only park with no
             * incoming interrupt: the actual code executes every command. */
            if(s->real->stopped||rom_wait(s->real)) {
                if(!s->real->stopped&&!s->startup_reported) {
                    s->startup_reported=true;
                    qemu_log_mask(LOG_GUEST_ERROR,"mask-rom-dsp: startup complete\n");
                }
                if(modules_running(s))timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+100000);
                else if(s->timer)timer_del(s->timer);
                report_snapshot(s,false);s->running=false;
                return;
            }
            OakResult r=pmb7850_dsp_step(s->real);
            if(r!=OAK_OK) {
                s->failed=true;
                report_halt(s,r);
                report_snapshot(s,true);s->running=false;
                return;
            }
        }
        /* Nominal clock budget, not a precise multi-clock PMB7850 model. */
        uint64_t cycles=s->real->cpu.cycles-start;
        uint64_t hz=real_clock(s,false);
        int64_t ns=MAX(1,(cycles*1000000000ULL+hz-1)/hz);
        timer_mod(s->timer,qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL)+ns);
        report_snapshot(s,false);s->running=false;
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

void pmb7850_oak_tpu_event(Pmb7850OakBridge *s,unsigned code,bool receiver)
{
    if(!s->real||s->failed||(s->control&1))return;
    advance_clock(s);
    pmb7850_dsp_tpu_event(s->real,code,receiver);
    pmb7850_oak_run(s);
}
void pmb7850_oak_pulse(Pmb7850OakBridge *s,uint16_t rising)
{
    if(!s->real)return;
    for(unsigned i=0;i<4;i++)if(rising&(1u<<i))pmb7850_dsp_mcu_pulse(s->real,i);
    if(rising&15){pmb7850_oak_run(s);report_snapshot(s,true);}
}
void pmb7850_oak_clock_req_write(Pmb7850OakBridge *s,uint16_t v)
{
    if(!s->real)return;
    /* Charge elapsed module clocks to the *old* clock request state.
     * No AFE/RF samples may accrue while their gate was off. */
    if(!(s->control&1))advance_clock(s);
    s->clock_req=v&7;
    s->real->clock_requests=s->clock_req;
    pmb7850_oak_run(s);
}
void pmb7850_oak_control_write(Pmb7850OakBridge *s,uint16_t v)
{
    if(!s->real)return;
    bool held=s->control&1;
    bool divider_changed=(s->control^v)&0x8000;
    if(!held&&!(v&1)&&divider_changed)advance_clock(s);
    if(!held&&(v&1))pmb7850_oak_reset(s);
    s->control=v&0x8001;
    if(held&&!(v&1)){
        /* Reset-held time is not executable DSP module time. */
        s->last_module_ns=qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
        s->module_remainder=0;
        pmb7850_oak_run(s);
    }else if(!held&&!(v&1)&&divider_changed)pmb7850_oak_run(s);
}
