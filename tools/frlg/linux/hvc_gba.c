// SPDX-License-Identifier: GPL-2.0
/*
 * The console, power switch and reset of the machine asm/rom/linux emulates on a Game Boy Advance.
 * CSR 0x7C1 is a buffer's address, a write to 0x7C2 shows that many bytes of it, 0x7C3 reads the next key or
 * -1, and a write to 0x7C4 turns the machine off (1) or starts it over (2). A key raises interrupt 11 once.
 */
#include <linux/console.h>
#include <linux/err.h>
#include <linux/init.h>
#include <linux/interrupt.h>
#include <linux/of.h>
#include <linux/of_irq.h>
#include <linux/percpu.h>
#include <linux/pm.h>
#include <linux/reboot.h>
#include <asm/csr.h>

#include "hvc_console.h"

static struct hvc_struct *gba_hvc;
static DEFINE_PER_CPU(int, gba_dev);

static ssize_t gba_put(uint32_t vtermno, const u8 *buf, size_t count)
{
	csr_write(0x7C1, buf);
	csr_write(0x7C2, count);
	return count;
}

static ssize_t gba_get(uint32_t vtermno, u8 *buf, size_t count)
{
	size_t i;

	for (i = 0; i < count; i++) {
		long c = csr_read(0x7C3);

		if (c < 0)
			break;
		buf[i] = c;
	}
	return i;
}

static irqreturn_t gba_key(int irq, void *id)
{
	if (hvc_poll(gba_hvc))
		hvc_kick();
	return IRQ_HANDLED;
}

/* At each open: hvc_console gives the size to the terminal that is open, and forgets it if none is. */
static int gba_open(struct hvc_struct *hp, int data)
{
	struct winsize size = { .ws_row = 20, .ws_col = 48 };

	hvc_resize(hp, size);
	return 0;
}

static const struct hv_ops gba_ops = {
	.notifier_add = gba_open,
	.get_chars = gba_get,
	.put_chars = gba_put,
};

static void gba_power_off(void)
{
	csr_write(0x7C4, 1);
}

static int gba_restart(struct notifier_block *nb, unsigned long mode, void *cmd)
{
	csr_write(0x7C4, 2);
	return NOTIFY_DONE;
}

static struct notifier_block gba_restart_nb = {
	.notifier_call = gba_restart,
	.priority = 128,
};

static int __init gba_console_init(void)
{
	return hvc_instantiate(0, 0, &gba_ops);
}
console_initcall(gba_console_init);

static int __init gba_hvc_init(void)
{
	struct device_node *np = of_find_compatible_node(NULL, NULL, "pokeldn,gba-console");
	int irq, rc;

	if (!np)
		return -ENODEV;
	pm_power_off = gba_power_off;
	register_restart_handler(&gba_restart_nb);
	irq = irq_of_parse_and_map(np, 0);
	gba_hvc = hvc_alloc(0, irq, &gba_ops, 128);
	if (IS_ERR(gba_hvc))
		return PTR_ERR(gba_hvc);
	rc = request_percpu_irq(irq, gba_key, "console", &gba_dev);
	if (rc)
		return rc;
	enable_percpu_irq(irq, IRQ_TYPE_NONE);
	return 0;
}
device_initcall(gba_hvc_init);
