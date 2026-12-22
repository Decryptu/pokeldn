#!/usr/bin/env python3
"""Add the emulated Game Boy Advance machine to a Linux source tree: patch_kernel.py TREE. Run once on a fresh tree."""
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
tree = pathlib.Path(sys.argv[1])


def edit(name, old, new):
    path = tree / name
    text = path.read_text()
    if new in text:
        return
    if text.count(old) != 1:
        raise SystemExit(f"{name}: expected once: {old!r}")
    path.write_text(text.replace(old, new))


shutil.copy(HERE / "timer-gba.c", tree / "drivers/clocksource/timer-gba.c")
shutil.copy(HERE / "hvc_gba.c", tree / "drivers/tty/hvc/hvc_gba.c")
dts = tree / "arch/riscv/boot/dts"
shutil.copy(HERE / "gba.dts", dts / "gba.dts")
edit("arch/riscv/boot/dts/Makefile", "subdir-y += allwinner\n", "dtb-$(CONFIG_HVC_GBA) += gba.dtb\nsubdir-y += allwinner\n")
edit("drivers/clocksource/Makefile", "obj-$(CONFIG_CLINT_TIMER)", "obj-$(CONFIG_HVC_GBA)\t\t+= timer-gba.o\nobj-$(CONFIG_CLINT_TIMER)")
edit("drivers/tty/hvc/Makefile", "obj-$(CONFIG_HVC_DRIVER)", "obj-$(CONFIG_HVC_GBA)\t\t+= hvc_gba.o\nobj-$(CONFIG_HVC_DRIVER)")
edit("drivers/tty/hvc/Kconfig", "config HVC_IRQ\n", "config HVC_GBA\n\tbool \"Console and timer of the emulated Game Boy Advance\"\n"
     "\tdepends on RISCV_M_MODE\n\tselect HVC_DRIVER\n\tselect HVC_IRQ\n\tselect TIMER_OF\n\nconfig HVC_IRQ\n")
# Time is in CSRs, not in a CLINT's memory.
edit("arch/riscv/Kconfig", "\tselect CLINT_TIMER if RISCV_M_MODE\n", "\n")
edit("arch/riscv/include/asm/timex.h", "#ifdef CONFIG_RISCV_M_MODE\n", "#if 0\n")
# A tick is a tenth of a second's work at 100 Hz on this machine.
edit("kernel/Kconfig.hz", "\tconfig HZ_100\n", "\tconfig HZ_24\n\t\tbool \"24 HZ\"\n\n\tconfig HZ_100\n")
edit("kernel/Kconfig.hz", "\tdefault 100 if HZ_100\n", "\tdefault 24 if HZ_24\n\tdefault 100 if HZ_100\n")
edit("Makefile", "KBUILD_CFLAGS += -Os\n", "KBUILD_CFLAGS += -Oz\n")
# Copies and fills are done by the console itself [asm/rom/linux/rv.c, CSRs 0x800 and 0x801]; Linux does short ones in bytes.
edit("arch/riscv/lib/memcpy.S", "\tmove t6, a0  /* Preserve return value */\n",
     "\tsltiu a3, a2, 12\n\tbnez a3, 9f\n\tcsrw 0x800, zero\n\tret\n9:\n\tmove t6, a0  /* Preserve return value */\n")
edit("arch/riscv/lib/memset.S", "\tmove t0, a0  /* Preserve return value */\n",
     "\tsltiu a3, a2, 12\n\tbnez a3, 9f\n\tcsrw 0x801, zero\n\tret\n9:\n\tmove t0, a0  /* Preserve return value */\n")
# What RISC-V always brings and this machine has not got.
kconfig = tree / "arch/riscv/Kconfig"
absent = ("SIFIVE_PLIC", "RISCV_APLIC", "RISCV_IMSIC", "COMMON_CLK", "RELOCATABLE", "PCI_DOMAINS_GENERIC", "PCI_MSI")
lines = [line for line in kconfig.read_text().splitlines(keepends=True)
         if not (line.startswith("\tselect ") and line.split()[1] in absent)]
kconfig.write_text("".join(lines))
