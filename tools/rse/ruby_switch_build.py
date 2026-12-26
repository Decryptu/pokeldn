#!/usr/bin/env python3
"""Build Ruby or Sapphire for the Switch FireRed/LeafGreen application: pret/pokeruby at BASE plus
pokeruby_switch.patch, built with GAME_REVISION=10 for one cartridge [docs/rse_switch_build.md].

    ./.venv/bin/python tools/rse/ruby_switch_build.py --tree ~/pokeruby_switch --version ruby --cart BPRE
    ./.venv/bin/python tools/rse/ruby_switch_build.py --tree DIR --agbcc ~/agbcc --version sapphire --cart BPRF --compare

--tree is cloned when absent. --agbcc installs pret/agbcc into the tree first. --cpp names a C
preprocessor when arm-none-eabi-cpp is missing (Homebrew: /opt/homebrew/bin/cpp-16). --compare also
builds the unpatched rev2 ROM and checks it against pret's sha1, which proves the patch leaves
REVISION 2 alone.
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from pokeldn.frlg.gift import rom_transfer  # noqa: E402
from pokeldn.frlg.rom import builds  # noqa: E402

PATCH = os.path.join(HERE, "pokeruby_switch.patch")
UPSTREAM = "https://github.com/pret/pokeruby.git"
BASE = "5784633ce4ef7ade1a7f2d2d0c288e3d5e6cdd7f"

# librfu_sio32id.o in each Switch cartridge [builds.SIO32ID]. The Japanese cartridges are refused by
# rom_transfer and are not built.
CARTS = {code: at for code, at in builds.SIO32ID.items() if not code.endswith("J")}
VERSIONS = ("ruby", "sapphire")


def run(cmd, cwd=None):
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def git_ok(tree, *args):
    return subprocess.run(["git", *args], cwd=tree, capture_output=True).returncode == 0


def prepare(tree):
    if not os.path.isdir(tree):
        run(["git", "clone", UPSTREAM, tree])
    if git_ok(tree, "apply", "--reverse", "--check", PATCH):
        print("patch already applied", flush=True)
        return
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tree, capture_output=True, text=True).stdout.strip()
    if head != BASE:
        run(["git", "checkout", "-q", BASE], cwd=tree)
    run(["git", "apply", PATCH], cwd=tree)


def make(tree, cpp, jobs, *targets):
    cmd = ["make", f"-j{jobs}", *targets]
    if cpp:
        cmd.append(f"CPP={cpp}")
    run(cmd, cwd=tree)


def placed_at(map_path):
    """-> the address the linker gave src/librfu_sio32id.o's .text."""
    text = open(map_path).read()
    m = re.search(r"^ \.text\s+0x([0-9a-f]+)\s+0x[0-9a-f]+ src/librfu_sio32id\.o", text, re.M)
    return int(m.group(1), 16) if m else None


def build_one(tree, cpp, jobs, version, cart):
    make(tree, cpp, jobs, f"{version}_switch", f"SWITCH_CART={cart}")
    stem = os.path.join(tree, f"poke{version}_switch_{cart}")
    at = placed_at(stem + ".map")
    if at != CARTS[cart]:
        sys.exit(f"the wireless driver landed at {at and hex(at)}, not {CARTS[cart]:#x}; do not use this ROM")
    rom = open(stem + ".gba", "rb").read()
    rom_transfer.with_wrapper_patches(rom_transfer.blocks_of(rom), cart)
    print(f"{stem}.gba  {len(rom)} bytes  sha1 {hashlib.sha1(rom).hexdigest()}  driver at {at:#x}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", required=True, help="pokeruby checkout to patch and build (cloned if absent)")
    ap.add_argument("--version", default="ruby", choices=(*VERSIONS, "both"),
                    help="game version to build (ruby, sapphire, or both)")
    ap.add_argument("--cart", default="BPRE", choices=(*sorted(CARTS), "all"),
                    help="the cartridge the ROM replaces (or all ten Latin cartridges)")
    ap.add_argument("--agbcc", help="a pret/agbcc checkout built with build.sh; installed into the tree")
    ap.add_argument("--cpp", help="C preprocessor, when arm-none-eabi-cpp is not on PATH")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--compare", action="store_true", help="also build REVISION 2 and run pret's compare")
    args = ap.parse_args()

    tree = os.path.abspath(os.path.expanduser(args.tree))
    prepare(tree)
    if args.agbcc:
        run(["./install.sh", tree], cwd=os.path.expanduser(args.agbcc))
    versions = VERSIONS if args.version == "both" else (args.version,)
    carts = sorted(CARTS) if args.cart == "all" else (args.cart,)
    if args.compare:
        for version in versions:
            make(tree, args.cpp, args.jobs, "compare", f"GAME_VERSION={version.upper()}", "GAME_REVISION=2")
    for version in versions:
        for cart in carts:
            build_one(tree, args.cpp, args.jobs, version, cart)


if __name__ == "__main__":
    main()
