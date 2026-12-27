#!/usr/bin/env python3
"""Object that holds the sections of a unit linked into another module.

A game linked in one go can keep a section of the units of an overlay in the main program:
the virtual tables (`.vtables`) of the classes of an overlay stay in memory with those of the
main program, though their code is in the overlay. `compile.py --detached-section .vtables`
marks the symbols of such a section in the object of the unit; the linker script of the overlay
leaves the section out. This script writes an object with that section alone, for the link of
the other module.

The addresses are those of the linked overlay: each symbol the section refers to and that <elf>
defines becomes an absolute symbol, weak, so that a definition of the other module comes first
(a function of the main program). A symbol that <elf> does not know stays undefined.

usage: detached.py <section> <elf of the unit's module> <object of the unit> <output>
"""
import struct
import sys
from pathlib import Path

SUFFIX = ".detached"  # compile.py gives it to the symbols of the section
SHT_PROGBITS, SHT_SYMTAB, SHT_STRTAB, SHT_REL = 1, 2, 3, 9
SHF_ALLOC = 2
SHN_ABS = 0xFFF1
STB_GLOBAL, STB_WEAK, STT_OBJECT = 1, 2, 1


class Elf:
    def __init__(self, path: Path) -> None:
        self.data = data = path.read_bytes()
        if data[:6] != b"\x7fELF\x01\x01":
            sys.exit(f"detached.py: {path}: not a 32-bit little-endian ELF file")
        self.flags, = struct.unpack_from("<I", data, 0x24)
        offset, = struct.unpack_from("<I", data, 0x20)
        size, count, names = struct.unpack_from("<3H", data, 0x2E)
        self.sections = [struct.unpack_from("<10I", data, offset + i * size) for i in range(count)]
        self.names = [self.string(names, s[0]) for s in self.sections]
        self.symbols = []  # name, value, size, info, section
        for s in self.sections:
            if s[1] == SHT_SYMTAB:
                for at in range(s[4], s[4] + s[5], 16):
                    name, value, length, info, _, section = struct.unpack_from("<IIIBBH", data, at)
                    self.symbols.append((self.string(s[6], name), value, length, info, section))

    def string(self, table: int, offset: int) -> str:
        start = self.sections[table][4] + offset
        return self.data[start:self.data.index(0, start)].decode("latin1")


def main() -> None:
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    section, linked, unit = sys.argv[1], Elf(Path(sys.argv[2])), Elf(Path(sys.argv[3]))
    values = {name: value for name, value, _, _, index in linked.symbols if name and index}

    content, align = bytearray(), 4
    symbols, relocs, known = [], [], {}
    for index, s in enumerate(unit.sections):
        if unit.names[index] != section or s[1] != SHT_PROGBITS:
            continue
        own = [y for y in unit.symbols if y[4] == index and y[3] >> 4 and y[0].endswith(SUFFIX)]
        if not own:
            continue  # the table of a class of another unit, or one that compile.py removed
        content += bytes(-len(content) % max(s[8], 1))
        base, align = len(content), max(align, s[8])
        content += unit.data[s[4]:s[4] + s[5]]
        symbols += [(name[:-len(SUFFIX)], base + value, size, STB_GLOBAL << 4 | STT_OBJECT, 1)
                    for name, value, size, _, _ in own]
        for r in unit.sections:
            if r[1] != SHT_REL or r[7] != index:
                continue
            for at in range(r[4], r[4] + r[5], 8):
                offset, info = struct.unpack_from("<II", unit.data, at)
                name, _, _, _, _ = unit.symbols[info >> 8]
                if not name:
                    sys.exit(f"detached.py: {sys.argv[3]}: {section}+0x{offset:X} refers to a symbol without a name")
                known.setdefault(name, None)
                relocs.append((base + offset, name, info & 0xFF))
    if not symbols:
        sys.exit(f"detached.py: {sys.argv[3]}: no symbol marked in {section} (compile.py --detached-section)")
    held = {name for name, *_ in symbols}
    for name in known:
        if name in held:
            continue
        symbols.append((name, values[name], 0, STB_WEAK << 4, SHN_ABS) if name in values
                       else (name, 0, 0, STB_GLOBAL << 4, 0))

    strings, table = bytearray(b"\0"), bytearray(16)
    place = {}
    for number, (name, value, size, info, index) in enumerate(symbols, 1):
        place[name] = number
        table += struct.pack("<IIIBBH", len(strings), value, size, info, 0, index)
        strings += name.encode("latin1") + b"\0"
    entries = b"".join(struct.pack("<II", offset, place[name] << 8 | kind) for offset, name, kind in relocs)
    parts = [("", 0, 0, b"", 0, 0, 0, 0), (section, SHT_PROGBITS, SHF_ALLOC, bytes(content), 0, 0, align, 0),
             (".rel" + section, SHT_REL, 0, entries, 3, 1, 4, 8), (".symtab", SHT_SYMTAB, 0, bytes(table), 4, 1, 4, 16),
             (".strtab", SHT_STRTAB, 0, bytes(strings), 0, 0, 1, 0)]
    names = bytearray(b"\0")
    starts = []
    for name, *_ in parts + [(".shstrtab",)]:
        starts.append(len(names) if name else 0)
        names += name.encode() + b"\0" if name else b""
    parts.append((".shstrtab", SHT_STRTAB, 0, bytes(names), 0, 0, 1, 0))
    out, headers = bytearray(52), bytearray()
    for start, (_, kind, flags, data, link, info, boundary, entry) in zip(starts, parts):
        out += bytes(-len(out) % 4)
        headers += struct.pack("<10I", start, kind, flags, 0, len(out) if kind else 0, len(data), link, info, boundary, entry)
        out += data
    out += bytes(-len(out) % 4)
    struct.pack_into("<16sHHIIIIIHHHHHH", out, 0, unit.data[:16], 1, 8, 1, 0, 0, len(out), unit.flags, 52, 0, 0,
                     40, len(parts), len(parts) - 1)
    Path(sys.argv[4]).parent.mkdir(parents=True, exist_ok=True)
    Path(sys.argv[4]).write_bytes(out + headers)


if __name__ == "__main__":
    main()
