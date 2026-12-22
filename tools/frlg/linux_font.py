#!/usr/bin/env python3
"""Turn Spleen 5x8 (BSD 2-Clause, Frederic Cambus) into asm/rom/linux/font.h: linux_font.py spleen-5x8.bdf"""
import pathlib
import sys

OUT = pathlib.Path(__file__).resolve().parents[2] / "asm/rom/linux/font.h"


def main():
    glyphs, code, rows = {}, None, None
    for line in open(sys.argv[1], encoding="utf-8"):
        word = line.split()
        if word[:1] == ["ENCODING"]:
            code = int(word[1])
        elif word[:1] == ["BITMAP"]:
            rows = []
        elif word[:1] == ["ENDCHAR"]:
            glyphs[code], rows = rows, None
        elif rows is not None:
            rows.append(int(word[0], 16) >> 3)          # five pixels, the left one highest
    lines = ["/* Spleen 5x8, Copyright (c) 2018-2026 Frederic Cambus, BSD 2-Clause [asm/rom/linux/FONT_LICENSE].",
             " * Made by tools/frlg/linux_font.py: characters 32 to 126, a byte a row, the left pixel is bit 4. */",
             "static const u8 font[95][8] = {"]
    for code in range(32, 127):
        name = chr(code) if chr(code) != "\\" else "backslash"
        lines.append("    {" + ", ".join(f"0x{row:02X}" for row in glyphs[code]) + f"}},  /* {name} */")
    OUT.write_text("\n".join(lines) + "\n};\n", encoding="utf-8")


if __name__ == "__main__":
    main()
