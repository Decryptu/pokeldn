// SPDX-License-Identifier: GPL-2.0
/*
 * The timer of the machine asm/rom/linux emulates on a Game Boy Advance: the time CSRs count, and a
 * write to CSR 0x7C0 raises the timer interrupt that many ticks from now. No register is in memory.
 */
#include <linux/clockchips.h>
#include <linux/clocksource.h>
#include <linux/cpumask.h>
#include <linux/delay.h>
#include <linux/interrupt.h>
#include <linux/of_irq.h>
#include <linux/percpu.h>
#include <linux/sched_clock.h>
#include <asm/csr.h>
#include <asm/timex.h>

static u64 notrace gba_time(void)
{
	return get_cycles64();
}

static u64 gba_clocksource_read(struct clocksource *cs)
{
	return get_cycles64();
}

static struct clocksource gba_clocksource = {
	.name	= "gba",
	.rating	= 300,
	.mask	= CLOCKSOURCE_MASK(64),
	.flags	= CLOCK_SOURCE_IS_CONTINUOUS,
	.read	= gba_clocksource_read,
};

static int gba_next_event(unsigned long delta, struct clock_event_device *ce)
{
	csr_set(CSR_IE, IE_TIE);
	csr_write(0x7C0, delta);
	return 0;
}

static DEFINE_PER_CPU(struct clock_event_device, gba_event) = {
	.name		= "gba",
	.features	= CLOCK_EVT_FEAT_ONESHOT,
	.rating		= 100,
	.set_next_event	= gba_next_event,
};

static irqreturn_t gba_timer_interrupt(int irq, void *id)
{
	struct clock_event_device *ce = this_cpu_ptr(&gba_event);

	csr_clear(CSR_IE, IE_TIE);
	ce->event_handler(ce);
	return IRQ_HANDLED;
}

static int __init gba_timer_init(struct device_node *np)
{
	struct clock_event_device *ce = this_cpu_ptr(&gba_event);
	int irq = irq_of_parse_and_map(np, 0);
	int rc;

	if (!irq)
		return -ENODEV;
	clocksource_register_hz(&gba_clocksource, riscv_timebase);
	sched_clock_register(gba_time, 64, riscv_timebase);
	rc = request_percpu_irq(irq, gba_timer_interrupt, "timer", &gba_event);
	if (rc)
		return rc;
	ce->cpumask = cpumask_of(0);
	ce->irq = irq;
	clockevents_config_and_register(ce, riscv_timebase, 64, 0x7fffffff);
	enable_percpu_irq(irq, IRQ_TYPE_NONE);
	return 0;
}
TIMER_OF_DECLARE(gba, "pokeldn,gba-timer", gba_timer_init);
