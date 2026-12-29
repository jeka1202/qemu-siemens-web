#!/usr/bin/env python3
"""Preserve GPT prescaler phase when run bit stops/restarts the same timer.

The physical C60 test (egold-dev unit/gpt/test.c test_running_changes,
36b50f198be6b5c96657ab8e8f015e04610c241f) confirms nonzero ticks across 100
5us active bursts separated by stops, shorter than the slowest T4 tick.
Native 0.44 continuous control=13, sliced=0, independent T6=26 and 53.
Do not change internal WDT or PMIC watchdog behavior. Counter writes,
direction/prescaler changes, reloads and clock changes retain upstream rules.
"""
from pathlib import Path
import sys

def once(s,a,b):
    if s.count(a)!=1:raise RuntimeError(f"Missing or ambiguous anchor: {a}")
    return s.replace(a,b,1)

def apply(root):
    p=root/"include/hw/ifx16/mod.h";s=p.read_text()
    a="void ifx16_counter_configure(Ifx16Counter *counter, uint32_t divider, bool is_running, bool is_down);"
    s=once(s,a,a+"""
/* GPT retains the prescaler phase for a stopped timer with unchanged settings. */
void ifx16_counter_configure_gpt(Ifx16Counter *counter, uint32_t divider,
                                 bool is_running, bool is_down);
""")
    p.write_text(s)
    p=root/"hw/ifx16/mod.c";s=p.read_text()
    a="static int counter_post_load(void *opaque, int _version_id) {"
    s=once(s,a,"""/* The existing signed start timestamp also stores the paused GPT phase.
 * When stopped, a negative start records nanoseconds since the last count
 * boundary; nonnegative legacy/upstream stopped timestamps imply no phase.
 * A stopped counter never uses it for arithmetic except on this GPT resume.
 * The original migration field already preserves the signed timestamp.
 * Explicit count writes and clock reconfiguration reset the timestamp as
 * before. Other owners (including the internal WDT) use the old function.
 */
void ifx16_counter_configure_gpt(Ifx16Counter *counter, uint32_t divider,
                                 bool is_running, bool is_down)
{
    if (counter->divider != divider || counter->is_down != is_down ||
        !clock_is_enabled(counter->clock)) {
        ifx16_counter_configure(counter, divider, is_running, is_down);
        return;
    }
    if (counter->is_running == is_running)
        return;

    int64_t now = qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL);
    if (!is_running) {
        int64_t elapsed = MAX(now - counter->start, 0);
        uint64_t ticks = clock_ns_to_ticks(counter->clock, elapsed);
        uint64_t complete = ticks / divider;
        int64_t boundary = clock_ticks_to_ns(counter->clock, complete * divider);
        int64_t tick_ns = MAX(clock_ticks_to_ns(counter->clock, divider), 1);
        int64_t sub = MIN(MAX(elapsed - boundary, 0), tick_ns);
        counter->count = ifx16_counter_get(counter);
        counter->is_running = false;
        counter->start = -sub;
    } else {
        int64_t sub = counter->start < 0 ? -counter->start : 0;
        counter->is_running = true;
        counter->start = now - sub;
    }
    counter_schedule(counter);
}

"""+a)
    p.write_text(s)
    p=root/"hw/ifx16/gpt/gpt.c";s=p.read_text()
    a="        ifx16_counter_configure(&timer->counter, divider, is_running, timer->con & GPT_T2CON_T2UD);"
    s=once(s,a,"""        if (timer_mode(timer) == GPT_T2CON_T2M_TIMER)
            ifx16_counter_configure_gpt(&timer->counter, divider, is_running,
                                        timer->con & GPT_T2CON_T2UD);
        else
            ifx16_counter_configure(&timer->counter, divider, is_running,
                                    timer->con & GPT_T2CON_T2UD);""")
    p.write_text(s)
if __name__=="__main__":
    apply(Path(sys.argv[1]))
