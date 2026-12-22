#!/bin/bash
# The kernel image tools/frlg/linux.py takes: Linux 7.4 with BusyBox 1.38.0 in it, both GPL-2.0, from their published
# sources, this directory's configurations and patch_kernel.py. In a container, as a user (Buildroot refuses root):
#
#   docker run -d --name gbalinux -v gbalinux:/build -v "$PWD/tools/frlg/linux:/src:ro" debian:trixie sleep infinity
#   docker exec gbalinux bash /src/build.sh packages
#   docker exec -u build gbalinux bash /src/build.sh
#   docker cp gbalinux:/build/Image . && .venv/bin/python tools/frlg/linux.py --image Image
#
# The first time makes a compiler with uClibc-ng 1.0.59 for a RISC-V without an MMU (Buildroot 2026.11).
set -eo pipefail
B=/build J=${JOBS:-8}

if [ "$1" = packages ]; then
    apt-get update -q
    apt-get install -qy --no-install-recommends bc bison bzip2 ca-certificates cpio curl file flex g++ gcc-riscv64-linux-gnu git \
        libelf-dev libssl-dev make patch perl python3 rsync unzip wget xz-utils
    id build 2>/dev/null || useradd -m build
    chown build $B
    exit
fi

fetch() {  # url sha256
    f=$B/${1##*/}
    [ -f "$f" ] || curl -fL --retry 3 -o "$f" "$1"
    echo "$2  $f" | sha256sum -c -
}
cd $B
fetch https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.4.tar.xz 59e4a4492710120c2bbbb4308a230137d40e5c3addfda656ef443153f02c5db6
fetch https://busybox.net/downloads/busybox-1.38.0.tar.bz2 34f9ea6ff8636f2c9241153b9114eefa9e65674a45318ae1ef95bb5f31c53bb2

# --- the compiler and the C library ---
T=riscv32-buildroot-linux-uclibc
if [ ! -f $B/toolchain.done ]; then
    [ -d br ] || git -c advice.detachedHead=false clone -q --depth 1 -b 2026.11 https://github.com/buildroot/buildroot br
    [ "$(git -C br rev-parse HEAD)" = fdd5941e9753447802dc5fdcd67da3fc31f86659 ]
    cp /src/buildroot.config br/.config
    make -s -C br olddefconfig
    make -C br host-elf2flt host-gcc-initial uclibc-configure > toolchain.log 2>&1
    cd br/output/build/uclibc-1.0.59
    # no fenv: its instructions need an FPU; and small
    sed -i -E 's/^UCLIBC_HAS_FENV=y/# UCLIBC_HAS_FENV is not set/;
               s/^UCLIBC_EXTRA_CFLAGS=.*/UCLIBC_EXTRA_CFLAGS="-Oz -fno-asynchronous-unwind-tables -fno-unwind-tables"/' .config
    H=$B/br/output/host
    (yes "" || true) | make ARCH=riscv32 CROSS_COMPILE=$H/bin/$T- oldconfig > /dev/null 2>&1
    make -j$J ARCH=riscv32 CROSS_COMPILE=$H/bin/$T- PREFIX=$H/$T/sysroot HOSTCC=gcc install_dev install_runtime > $B/uclibc.log 2>&1
    cp -rn ../linux-headers-6.18.*/usr/include/* $H/$T/sysroot/usr/include/
    cd $B
    touch toolchain.done
fi
export PATH=$B/br/output/host/bin:$PATH
mkdir -p root

# --- BusyBox ---
rm -rf busybox-1.38.0
tar xf busybox-1.38.0.tar.bz2
cd busybox-1.38.0
make -s allnoconfig > /dev/null
settings() { grep '^CONFIG_' /src/busybox.config; }
SMALL="-Oz -fPIC -fno-asynchronous-unwind-tables -fno-unwind-tables"
settings | while read -r line; do sed -i -E "s|^(# )?${line%%=*}[ =].*|$line|" .config; done
sed -i -E "s|^CONFIG_CROSS_COMPILER_PREFIX=.*|CONFIG_CROSS_COMPILER_PREFIX=\"$T-\"|; s|^CONFIG_EXTRA_CFLAGS=.*|CONFIG_EXTRA_CFLAGS=\"$SMALL\"|
           s|^CONFIG_EXTRA_LDFLAGS=.*|CONFIG_EXTRA_LDFLAGS=\"-static -Wl,-elf2flt=-r -Wl,-elf2flt=-s16384\"|" .config
(yes "" || true) | make -s oldconfig > /dev/null 2>&1
settings | while read -r line; do grep -qxF -- "$line" .config || echo "BusyBox did not take $line"; done
make -j$J SKIP_STRIP=y > $B/busybox.log 2>&1
cp busybox_unstripped $B/root/busybox           # a flat binary: strip does not know it
for p in init fetch; do                         # --no-relax: a flat binary has no address 0 to be near
    $T-gcc -Oz -static -nostdlib -fPIC -fno-asynchronous-unwind-tables -Wall -Wl,--no-relax -Wl,-elf2flt=-r -Wl,-elf2flt=-s4096 \
        /src/$p.c -lgcc -o $B/root/$p
done
cd $B

# --- Linux ---
export ARCH=riscv CROSS_COMPILE=riscv64-linux-gnu- KBUILD_BUILD_USER=red KBUILD_BUILD_HOST=pallet-town
export KBUILD_BUILD_TIMESTAMP="Fri Jan 30 00:00:00 UTC 2004" KBUILD_BUILD_VERSION=1
rm -rf linux-7.4
tar xf linux-7.4.tar.xz
cd linux-7.4
python3 /src/patch_kernel.py .
make -s tinyconfig
scripts/kconfig/merge_config.sh -m .config /src/linux.config > /dev/null 2>&1
echo 'CONFIG_INITRAMFS_SOURCE="/src/root/files"' >> .config
make -s olddefconfig
grep -E '^(CONFIG_|# CONFIG_)' /src/linux.config | while read -r line; do
    case $line in
        "# "*) name=${line#\# }; ! grep -q "^${name%% *}=" .config || echo "Linux kept ${name%% *}" ;;
        *) grep -qxF -- "$line" .config || echo "Linux did not take $line" ;;
    esac
done
make -s -j$J Image > $B/linux.log 2>&1
cp arch/riscv/boot/Image vmlinux $B/
ls -l $B/Image
