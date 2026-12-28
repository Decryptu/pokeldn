#!/usr/bin/env python3
"""Package pokeldn_frlg into a distributable pokeldn_frlg.apworld ZIP archive."""

import pathlib
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "pokeldn_frlg"
OUT = HERE / "pokeldn_frlg.apworld"


def build(dest=OUT):
    dest = pathlib.Path(dest)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(SRC.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                zf.write(path, path.relative_to(HERE))
    return dest


if __name__ == "__main__":
    out = build()
    print(f"Built {out} ({out.stat().st_size} bytes)")
