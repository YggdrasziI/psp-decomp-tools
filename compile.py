#!/usr/bin/env python3
"""Compile one C/C++ file with SNC, then drop its empty allocated sections and make
its static initialization global.

SNC always emits `.rodata` and `.data`, 8-byte aligned, even when empty; GNU ld
still aligns the location counter for them, which moves everything after. The
original link shows no such padding, so empty sections are removed.

The static initialization of a file (`__sti__<file>_cpp`) is a local symbol, but the
`.cplinit` table, still assembly, refers to it by name (config/<version>/
symbol_addrs.txt): it is made global.

A game whose link merged the read-only data into `.data` (no `.rodata` in the
image) needs the same in each unit before its data can sit at its own place in the
linker script: `--rename-section .rodata=.data` renames every section of that name
(switch jump tables, constants) and makes it writable data. Flags after the new
name (`--rename-section <old>=<new>,<flags>`, objcopy's) replace those: the same name
with `alloc,load,readonly,data,contents` keeps a section where it is but drops its
merge flag, for a link that did not merge constants and strings
(`.rodata.cst4`, `.rodata.str1.4`) where GNU ld would.

A file compiled in another directory than the build's (its `__FILE__` strings and
include paths as the original build had them): `--cwd <dir>` runs the compiler there.
An argument naming an existing path under `<dir>` (the source) is given relative to
it, any other existing path (the compiler, a script) absolute, `<out.o>` absolute;
flags are passed as they are, so their paths must be relative to `<dir>`.

Header dependencies, for a GCC-compatible compiler: `--depfile <file>` adds `-MD -MF`
to the compilation and writes `<file>` in the form ninja reads (`depfile = $out.d`,
`deps = gcc`): the headers the source includes, as paths relative to the build's
directory wherever the compiler ran (`--cwd`, a Linux compiler under WSL: `/mnt/<x>/`
becomes `<X>:/`). Headers that do not exist on this machine (the compiler's own, in
its Linux install) are left out. `--depfile-mw <file>` does the same with a Metrowerks
compiler (`-gccdep -MD`, which writes `<object>.d` next to the object).

A third-party source kept unmodified may hold functions the original link dropped
(unused ones): `--drop-function <name>` removes the function's own section from the
object, with its relocations and the sections that only describe it. It needs a
compiler that gives each function its own section (Metrowerks does). <name> may also
be a data object with a section of its own (an unused table or version string). The
local data that only dropped sections refer to (their strings, constants and jump
tables) goes with them.

`--extern-function <name>` is for a function that another object of the link holds, but
that this source must define too, because the compiler uses what it knows of the body
(Metrowerks keeps an argument register across a call to a static function defined
earlier in the file). The calls are bound to a new undefined symbol <name>, then the
function is removed as by `--drop-function`: the link must define <name>.

A GCC built with the Sony binutils 2.14 assembler of the PSP SDK 1.3.1 (`allegrex
(mips2)`) cannot assemble the unaligned loads and stores `lwl`, `lwr`, `swl`, `swr`
that GCC emits for copies of unaligned structures, though the Allegrex has them:
`--unaligned-words` compiles to assembly (`-S`), writes each of them as its `.word`
encoding, then assembles with the same compiler command. The assembler expands none
of them (a numeric offset that fits) and moves none of them inside `.set noreorder`;
under `.set reorder` it only moves the instruction just before a branch or jump into
its delay slot, which a `.word` would not fill: an unaligned access there, or any
other form, stops the build. So the bytes are the same. An offset that is a
relocation (`lwr $6,%lo(sym)($3)`, a copy of a constant string) cannot be a `.word`:
it is assembled as the aligned access of the same form (`lw`/`sw`, same relocation)
after a label `__compile_py_unaligned_<op>_<n>`, and the opcode of the word at each
such label is set back to `<op>` in the object before objcopy removes the labels.

GCC describes a function of a `.gnu.linkonce.t.<name>` section in `.eh_frame` with a
relocation against the section itself. When the link keeps another object's copy of
the function, GNU ld writes 0 there; the linker of a game whose `.eh_frame` entries of
the discarded copies hold the kept copy's address used the kept section instead.
`--linkonce-symbols` gives the same bytes: each `R_MIPS_32` against the section
symbol of a `.gnu.linkonce.t.<name>` section, from another section, is made a
relocation against the global or weak symbol `<name>` when that symbol is defined at
the start of the section, so the link resolves it to the copy it keeps.

`--section-align <name>=<n>` raises the alignment of every section <name> of the
object to <n>, one that is already larger is kept (mwcc writes one `.text` per function, one `.rodata` per jump table):
for a module whose original link starts each of them on that boundary, with zero
words between them, while the compiler's sections are only 4-aligned.

`--e-flags <hex>` writes <hex> as the ELF header flags of the object. A GCC with
the Allegrex patch marks its objects with machine 0xa2, which a later objdump reads
as another CPU (Loongson gs464); GNU ld copies it into the linked ELF, and tools that
disassemble that ELF (prototypes.py) then decode some words differently. The flags
of the other objects of the link keep the disassembly as it was; the image is the
same either way.

`--plain-members <regex>` is for a class whose member functions have no known name and
are called by their address (`Foo::func_08801234`), in a project whose split names the
symbols so: a Metrowerks object holds `func_08801234__3FooFv`. Each symbol, defined or
undefined, whose name before the class matches <regex> as a whole gets that name alone,
or its first group when the regex has groups and the first one takes part in the match
(a module that names the functions of another one without the suffix of that module).
Only members are renamed (`__`, the length of the class name, that name, `F` or `CF`), not
overloaded free functions; two members that would get the same name stop the build.
The link then no longer tells a member from a free function of the same name: the
sources must agree on which one it is.

`--symbol-names <file>` names the symbols of a C++ class that no source can name: its
destructor (`__dt__3FooFv`), its virtual table (`__vt__3Foo`), `operator delete`
(`__dl__FPv`). Each line of <file> (`#` starts a comment) is `<object symbol> <name>`;
the symbols the object does not have are skipped, and <name> goes through
`--plain-members` like the name of a member. With a third word, `extern`, another
object of the link holds the symbol (a virtual table that the project keeps as data,
and that the compiler emits with the first virtual function of the class): where the
object defines it, its references are bound to an undefined symbol and it is removed,
as by `--extern-function`. The same for an inline destructor or constructor, that the
compiler writes in every object that needs its address; a fourth word then names the
object of the project that holds it (its file name up to the first dot), where it stays
and is made global (Metrowerks gives it a binding of its own, 13, that objcopy makes local).
Given twice, the lines of the second file replace those of the first one for the same
symbol: a module that has its own copy of a table or of an inline function.

`--detached-section <section>` is for a unit whose <section> is linked into another module
(detached.py): the symbols that this object holds there (the fourth word above) get the suffix
`.detached`, and the references of the object to them are bound to an undefined symbol.

`--static-init <name>` names the function that builds the global objects of a Metrowerks
C++ file (section `.init`): the compiler calls it `__sinit_<file>`, padded with spaces.
An object without one, or with several, stops the build.

`--unused-function <regex>` removes the functions whose symbol matches <regex> as a whole and
that nothing in the object refers to, as by `--drop-function` (a use of one stops the build): the
linker of Metrowerks leaves out what nothing uses, GNU ld links the whole section. For the
functions of a class that the compiler writes although each use is inline (the destructor of a base).

usage: compile.py [--rename-section <old>=<new>[,<flags>]]... [--drop-function <name>]...
                  [--extern-function <name>]... [--detached-section <section>]
                  [--unaligned-words] [--linkonce-symbols] [--cwd <dir>]
                  [--section-align <name>=<n>]... [--e-flags <hex>] [--plain-members <regex>]
                  [--symbol-names <file>]... [--static-init <name>]
                  [--unused-function <regex>]
                  <objcopy> <out.o> <compiler command...>
(the compiler command must write <out.o>; with --unaligned-words it must be
`<compiler> ... -c ... -o <out.o> ... <source>`, the source last)
"""

import re
import struct
import os
import subprocess
import sys
from pathlib import Path

SHF_ALLOC = 0x2
SHT_SYMTAB, SHT_REL = 2, 9
STT_OBJECT, STT_FUNC, STT_SECTION = 1, 2, 3
STB_GLOBAL, STB_WEAK = 1, 2
R_MIPS_32 = 2
# suffix of the sections to remove: several sections of an object can share a name
# (Metrowerks: one `.text` per function), so they are renamed one by one, by header,
# and objcopy removes that name
DROPPED = ".dropped"
DETACHED = ".detached"  # suffix of the symbols of --detached-section, read by detached.py

UNALIGNED_OPS = {"lwl": 0x22, "lwr": 0x26, "swl": 0x2A, "swr": 0x2E}
GPR_NAMES = ["zero", "at", "v0", "v1", "a0", "a1", "a2", "a3", "t0", "t1", "t2", "t3", "t4",
             "t5", "t6", "t7", "s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "t8", "t9",
             "k0", "k1", "gp", "sp", "fp", "ra"]
GPRS = {f"${i}": i for i in range(32)} | {f"${n}": i for i, n in enumerate(GPR_NAMES)} | {"$s8": 30}
UNALIGNED = re.compile(r"^(\s*)(lwl|lwr|swl|swr)\s+(\$\w+)\s*,\s*(-?\d+)\s*\(\s*(\$\w+)\s*\)\s*$")
UNALIGNED_RELOC = re.compile(r"^(\s*)(lwl|lwr|swl|swr)\s+(\$\w+)\s*,\s*(%lo\([^()]*\)(?:[+-]\d+)?)"
                             r"\s*\(\s*(\$\w+)\s*\)\s*$")
ALIGNED_OF = {"lwl": "lw", "lwr": "lw", "swl": "sw", "swr": "sw"}
UNALIGNED_LABEL = "__compile_py_unaligned_"


def next_is_branch(lines: list[str]) -> bool:
    """Whether the next instruction is a branch or jump (a label in between: no)."""
    for line in lines:
        s = line.split("#")[0].strip()
        if not s or (s.startswith(".") and not s.endswith(":")):
            continue
        if s.endswith(":"):
            return False
        return s.split()[0].startswith(("b", "j"))
    return False


def unaligned_words(text: str, name: str) -> str:
    """Write GCC's lwl/lwr/swl/swr as their `.word` encoding (module docstring)."""
    noreorder = False
    out = []
    lines = text.splitlines(keepends=True)
    for n, line in enumerate(lines, 1):
        words = line.split()
        if words and words[0] == ".set" and len(words) > 1:
            noreorder = {"noreorder": True, "reorder": False}.get(words[1], noreorder)
        if not words or words[0] not in UNALIGNED_OPS:
            out.append(line)
            continue
        m = UNALIGNED.match(line.rstrip("\r\n")) or UNALIGNED_RELOC.match(line.rstrip("\r\n"))
        if not m or m.group(3) not in GPRS or m.group(5) not in GPRS:
            sys.exit(f"compile.py: {name}:{n}: unexpected form: {line.strip()}")
        if not noreorder and next_is_branch(lines[n:]):
            sys.exit(f"compile.py: {name}:{n}: {m.group(2)} before a branch under .set reorder")
        if m.re is UNALIGNED_RELOC:
            # assembled aligned, opcode set back in the object (module docstring)
            out.append(f"{UNALIGNED_LABEL}{m.group(2)}_{n}:\n"
                       f"{m.group(1)}{ALIGNED_OF[m.group(2)]}\t{m.group(3)},{m.group(4)}({m.group(5)})"
                       f"\t# {line.strip()}\n")
            continue
        offset = int(m.group(4))
        if not -0x8000 <= offset < 0x8000:
            sys.exit(f"compile.py: {name}:{n}: offset out of range")
        word = (UNALIGNED_OPS[m.group(2)] << 26 | GPRS[m.group(5)] << 21
                | GPRS[m.group(3)] << 16 | offset & 0xFFFF)
        out.append(f"{m.group(1)}.word\t0x{word:08x}\t# {line.strip()}\n")
    return "".join(out)


def restore_unaligned(path: Path) -> bool:
    """Set the opcode of the word at each `__compile_py_unaligned_<op>_<n>` label back
    to `<op>` (module docstring); False if the object has no such label."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, _shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    headers = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]
    symtab = next(i for i, h in enumerate(headers) if h[1] == SHT_SYMTAB)
    strtab = headers[headers[symtab][6]][4]
    found = False
    for k in range(headers[symtab][5] // 16):
        name, value, _size, _info, _other, shndx = struct.unpack_from("<IIIBBH", d, headers[symtab][4] + k * 16)
        name = d[strtab + name:d.index(b"\0", strtab + name)].decode()
        if not name.startswith(UNALIGNED_LABEL):
            continue
        op = name[len(UNALIGNED_LABEL):].split("_")[0]
        at = headers[shndx][4] + value
        word, = struct.unpack_from("<I", d, at)
        struct.pack_into("<I", d, at, UNALIGNED_OPS[op] << 26 | word & 0x03FFFFFF)
        found = True
    if found:
        path.write_bytes(d)
    return found


def in_dir(command: list[str], out: Path, cwd: Path) -> list[str]:
    """The command's paths for a compiler run in `cwd` (module docstring)."""
    base = cwd.resolve()
    result = []
    for arg in command:
        path = Path(arg)
        if path == out:
            result.append(str(out.resolve()))
        elif not arg.startswith("-") and path.exists():
            full = path.resolve()
            result.append(full.relative_to(base).as_posix() if full.is_relative_to(base) else str(full))
        else:
            result.append(arg)
    return result


def write_depfile(raw: Path, depfile: Path, target: str, cwd: Path | None, mw: bool = False) -> None:
    """Turn the compiler's dependency file into ninja's (module docstring)."""
    text = raw.read_text(encoding="utf-8", errors="replace").replace("\\\n", " ")
    raw.unlink(missing_ok=True)
    if mw:
        # one name a line, Windows paths, nothing escaped (wibo shows `/` as `Z:`)
        names = [re.sub(r"^[Zz]:(?=/)", "", n.strip().replace("\\", "/")) if os.name != "nt"
                 else n.strip().replace("\\", "/")
                 for n in text.partition(": ")[2].replace("  ", "\n").replace("\t", "\n").split("\n") if n.strip()]
    else:
        names = re.findall(r"(?:[^\s\\]|\\.)+", text.partition(": ")[2])
    root = Path.cwd().resolve()
    base = (cwd or root).resolve()
    deps = []
    for name in names:
        name = name.replace("\\ ", " ")
        if m := re.match(r"^/mnt/([a-z])/(.*)$", name):
            path = Path(f"{m.group(1).upper()}:/{m.group(2)}")
        else:
            path = Path(name) if Path(name).is_absolute() else base / name
        if not path.exists():
            continue
        path = path.resolve()
        shown = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
        if shown not in deps:
            deps.append(shown)
    depfile.write_text(target + ": " + " ".join(d.replace(" ", "\\ ") for d in deps) + "\n",
                       encoding="utf-8", newline="\n")


def compile_unaligned_words(command: list[str], out: Path, cwd: Path | None = None) -> int:
    """Compile to assembly, rewrite the unaligned accesses, assemble (module docstring)."""
    if command.count("-c") != 1 or command.count("-o") != 1:
        sys.exit("compile.py: --unaligned-words: the command needs one -c and one -o")
    asm = out.with_name(out.name + ".s")
    o = command.index("-o")
    first = [a if a != "-c" else "-S" for a in command]
    first[o + 1] = str(asm)
    result = subprocess.run(first, cwd=cwd)
    if result.returncode:
        return result.returncode
    try:
        text = asm.read_text(encoding="utf-8")
        asm.write_text(unaligned_words(text, str(asm)), encoding="utf-8", newline="\n")
        return subprocess.run(command[:-1] + [str(asm)], cwd=cwd).returncode
    finally:
        asm.unlink(missing_ok=True)


def extern_functions(path: Path, functions: list[str], unused: tuple | list = ()) -> None:
    """Bind the references to each of `functions`, from the other allocated sections, to
    a new undefined global symbol of the same name (module docstring). The new symbols
    go at the end of the symbol table, after the local ones, as ELF requires."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    headers = [list(struct.unpack_from("<10I", d, shoff + i * shentsize)) for i in range(shnum)]
    symtab = next(i for i, h in enumerate(headers) if h[1] == SHT_SYMTAB)
    offset, size, strtab = headers[symtab][4], headers[symtab][5], headers[symtab][6]
    table = bytearray(d[offset:offset + size])
    symbols = [struct.unpack_from("<IIIBBH", table, k * 16) for k in range(size // 16)]

    def string(at: int) -> str:
        start = headers[strtab][4] + at
        return d[start:d.index(b"\0", start)].decode()

    for function in functions:
        found = [k for k, s in enumerate(symbols)
                 if s[3] & 0xF in (STT_FUNC, STT_OBJECT) and 0 < s[5] < shnum and string(s[0]) == function]
        if len(found) != 1:
            sys.exit(f"compile.py: --extern-function {function}: {len(found)} symbols in {path}")
        old, new, bound = found[0], len(table) // 16, 0
        for h in headers:
            if h[1] != SHT_REL or not headers[h[7]][2] & SHF_ALLOC or h[7] == symbols[old][5]:
                continue
            for k in range(h[5] // 8):
                info, = struct.unpack_from("<I", d, h[4] + k * 8 + 4)
                if info >> 8 == old:
                    struct.pack_into("<I", d, h[4] + k * 8 + 4, new << 8 | info & 0xFF)
                    bound += 1
        if not bound and function in unused:
            continue
        if not bound:
            sys.exit(f"compile.py: --extern-function {function}: nothing in {path} refers to it")
        table += struct.pack("<IIIBBH", symbols[old][0], 0, 0, STB_GLOBAL << 4, 0, 0)
    headers[symtab][4], headers[symtab][5] = len(d) + -len(d) % 4, len(table)
    d += bytes(-len(d) % 4) + table
    struct.pack_into("<10I", d, shoff + symtab * shentsize, *headers[symtab])
    path.write_bytes(d)


def mark_dropped(path: Path, functions: list[str]) -> bool:
    """Rename to `<name>.dropped` the sections objcopy must remove; False if none.

    - every empty allocated section;
    - the section that holds each of `functions` (all its symbols must be in the
      list), the relocation sections that apply
      to a marked section, and the non-allocated sections whose relocations refer to
      a symbol of a marked section (Metrowerks' per-function `.mwcats`). An allocated
      section that refers to a dropped function is an error: the function is used;
    - the allocated sections without a global symbol that only marked sections refer to."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    headers = [list(struct.unpack_from("<10I", d, shoff + i * shentsize)) for i in range(shnum)]

    def string(table: int, offset: int) -> str:
        start = headers[table][4] + offset
        return d[start:d.index(b"\0", start)].decode()

    marked = {i for i, h in enumerate(headers) if h[2] & SHF_ALLOC and h[5] == 0}
    if functions:
        symtab = next(i for i, h in enumerate(headers) if h[1] == SHT_SYMTAB)
        symbols = [struct.unpack_from("<IIIBBH", d, headers[symtab][4] + k * 16)
                   for k in range(headers[symtab][5] // 16)]
        code = {}  # section -> names of its functions and objects
        shared = set()  # sections with a symbol other objects can use
        for name, _value, _size, info, _other, shndx in symbols:
            if info & 0xF in (STT_FUNC, STT_OBJECT) and 0 < shndx < shnum:
                code.setdefault(shndx, []).append(string(headers[symtab][6], name))
            if info >> 4 in (STB_GLOBAL, STB_WEAK):
                shared.add(shndx)
        users = {}  # allocated section -> the allocated sections that refer to it
        for h in headers:
            if h[1] == SHT_REL and headers[h[7]][2] & SHF_ALLOC:
                for k in range(h[5] // 8):
                    target = symbols[struct.unpack_from("<I", d, h[4] + k * 8 + 4)[0] >> 8][5]
                    if 0 < target < shnum and target != h[7]:
                        users.setdefault(target, set()).add(h[7])
        for function in functions:
            found = [shndx for shndx, names in code.items() if function in names]
            if len(found) != 1:
                sys.exit(f"compile.py: --drop-function {function}: {len(found)} symbols in {path}")
            if not set(code[found[0]]) <= set(functions):
                sys.exit(f"compile.py: --drop-function {function}: its section holds other symbols")
            marked.add(found[0])
        grown = True
        while grown:
            grown = False
            for i, used_by in users.items():
                if i not in marked and i not in shared and headers[i][2] & SHF_ALLOC and used_by <= marked:
                    marked.add(i)
                    grown = True
            for i, h in enumerate(headers):
                if h[1] != SHT_REL or i in marked:
                    continue
                if h[7] in marked:
                    marked.add(i)
                    grown = True
                    continue
                for k in range(h[5] // 8):
                    _offset, info = struct.unpack_from("<II", d, h[4] + k * 8)
                    if symbols[info >> 8][5] not in marked:
                        continue
                    if headers[h[7]][2] & SHF_ALLOC:
                        sys.exit(f"compile.py: --drop-function: section {string(shstrndx, headers[h[7]][0])} "
                                 f"of {path} refers to a dropped function")
                    marked.update((i, h[7]))
                    grown = True
                    break
    if not marked:
        return False
    # new section name table: the old one, then the names of the marked sections
    names = bytearray(d[headers[shstrndx][4]:headers[shstrndx][4] + headers[shstrndx][5]])
    for i in sorted(marked):
        new = string(shstrndx, headers[i][0]) + DROPPED
        headers[i][0] = len(names)
        names += new.encode() + b"\0"
    headers[shstrndx][4], headers[shstrndx][5] = len(d), len(names)
    d += names
    for i, h in enumerate(headers):
        struct.pack_into("<10I", d, shoff + i * shentsize, *h)
    path.write_bytes(d)
    return True


def linkonce_symbols(path: Path) -> None:
    """Retarget the data relocations against `.gnu.linkonce.t.<name>` section symbols
    at the symbol `<name>` (module docstring)."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    headers = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]

    def string(table: int, offset: int) -> str:
        start = headers[table][4] + offset
        return d[start:d.index(b"\0", start)].decode()

    symtab = next(i for i, h in enumerate(headers) if h[1] == SHT_SYMTAB)
    symbols = [struct.unpack_from("<IIIBBH", d, headers[symtab][4] + k * 16)
               for k in range(headers[symtab][5] // 16)]
    prefix = ".gnu.linkonce.t."
    named = {}  # linkonce section -> index of the global or weak symbol it is named after
    for k, (name, value, _size, info, _other, shndx) in enumerate(symbols):
        if info >> 4 not in (STB_GLOBAL, STB_WEAK) or value or not 0 < shndx < shnum:
            continue
        if string(shstrndx, headers[shndx][0]) == prefix + string(headers[symtab][6], name):
            named[shndx] = k
    changed = False
    for h in headers:
        if h[1] != SHT_REL:
            continue
        for k in range(h[5] // 8):
            _offset, info = struct.unpack_from("<II", d, h[4] + k * 8)
            symbol = symbols[info >> 8]
            section = symbol[5]
            if info & 0xFF == R_MIPS_32 and symbol[3] & 0xF == STT_SECTION and section in named and section != h[7]:
                struct.pack_into("<I", d, h[4] + k * 8 + 4, named[section] << 8 | R_MIPS_32)
                changed = True
    if changed:
        path.write_bytes(d)


def plain_members(path: Path, name: str) -> list[tuple[str, str]]:
    """(symbol, member name) of the member functions named <name> (module docstring)."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF":
        sys.exit(f"compile.py: {path}: not an ELF object")
    endian = "<" if data[5] == 1 else ">"
    shoff, = struct.unpack_from(endian + "I", data, 0x20)
    shentsize, shnum = struct.unpack_from(endian + "HH", data, 0x2E)
    sections = [struct.unpack_from(endian + "10I", data, shoff + i * shentsize) for i in range(shnum)]
    found = {}
    for _, kind, _, _, offset, size, link, _, _, entsize in sections:
        if kind != SHT_SYMTAB:
            continue
        for at in range(offset, offset + size, entsize):
            start = sections[link][4] + struct.unpack_from(endian + "I", data, at)[0]
            symbol = data[start:data.index(0, start)].decode("latin1")
            for m in re.finditer(r"__(\d+)", symbol):
                end = m.end() + int(m.group(1))
                member = re.fullmatch(name, symbol[:m.start()])
                if member and end < len(symbol) and re.match(r"C?F", symbol[end:]):
                    found[symbol] = (member.group(1) if member.re.groups else None) or member.group(0)
                    break
    if len(set(found.values())) != len(found):
        sys.exit(f"compile.py: {path}: --plain-members: two members with one name: {sorted(found)}")
    return sorted(found.items())


def read_symbols(path: Path) -> dict[str, bool]:
    """The symbols of an object: name -> defined in one of its sections."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF":
        sys.exit(f"compile.py: {path}: not an ELF object")
    endian = "<" if data[5] == 1 else ">"
    shoff, = struct.unpack_from(endian + "I", data, 0x20)
    shentsize, shnum = struct.unpack_from(endian + "HH", data, 0x2E)
    sections = [struct.unpack_from(endian + "10I", data, shoff + i * shentsize) for i in range(shnum)]
    found = {}
    for _, kind, _, _, offset, size, link, _, _, entsize in sections:
        for at in range(offset, offset + size, entsize) if kind == SHT_SYMTAB else ():
            name, _, _, _, _, section = struct.unpack_from(endian + "IIIBBH", data, at)
            start = sections[link][4] + name
            symbol = data[start:data.index(0, start)].decode("latin1")
            found[symbol] = found.get(symbol, False) or 0 < section < 0xFF00
    return found


def align_sections(path: Path, aligns: list[str]) -> None:
    """Raise the alignment of the sections of each `<name>=<n>` to n (a larger one is kept)."""
    data = bytearray(path.read_bytes())
    end = "<" if data[5] == 1 else ">"  # EI_DATA
    table, = struct.unpack_from(end + "I", data, 0x20)  # e_shoff
    size, count, names = struct.unpack_from(end + "3H", data, 0x2E)
    strings, = struct.unpack_from(end + "I", data, table + names * size + 0x10)
    wanted = {name: int(n) for name, n in (align.split("=") for align in aligns)}
    for at in range(table, table + count * size, size):
        start = strings + struct.unpack_from(end + "I", data, at)[0]
        least = wanted.get(data[start:data.index(0, start)].decode())
        if least and struct.unpack_from(end + "I", data, at + 0x20)[0] < least:
            struct.pack_into(end + "I", data, at + 0x20, least)
    path.write_bytes(data)


def detach(path: Path, section: str, names: list[str]) -> list[str]:
    """Those of the symbols `names` that `section` holds: their references go to an undefined
    symbol, and the symbol itself gets the suffix of detached.py. Returns them."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", d, 0x2E)
    headers = [list(struct.unpack_from("<10I", d, shoff + i * shentsize)) for i in range(shnum)]

    def string(table: int, offset: int) -> str:
        start = headers[table][4] + offset
        return d[start:d.index(b"\0", start)].decode("latin1")

    symtab = next(h for h in headers if h[1] == SHT_SYMTAB)
    table = headers[symtab[6]]
    strings = bytearray(d[table[4]:table[4] + table[5]])
    places = {}
    for at in range(symtab[4], symtab[4] + symtab[5], 16):
        offset, _, _, _, _, index = struct.unpack_from("<IIIBBH", d, at)
        if 0 < index < shnum and string(shstrndx, headers[index][0]) == section and string(symtab[6], offset) in names:
            places[string(symtab[6], offset)] = at
    if not places:
        return []
    extern_functions(path, list(places), list(places))  # adds symbols after the others: the places stay
    d = bytearray(path.read_bytes())
    moved, = struct.unpack_from("<I", d, shoff + headers.index(symtab) * shentsize + 0x10)
    for name, at in places.items():
        struct.pack_into("<I", d, at - symtab[4] + moved, len(strings))
        strings += (name + DETACHED).encode("latin1") + b"\0"
    at = shoff + symtab[6] * shentsize
    struct.pack_into("<II", d, at + 0x10, len(d), len(strings))
    path.write_bytes(d + strings)
    return list(places)


def make_global(path: Path, functions: list[str]) -> None:
    """Give the symbols `functions` the global binding (they are after the local ones already)."""
    d = bytearray(path.read_bytes())
    shoff, = struct.unpack_from("<I", d, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", d, 0x2E)
    headers = [struct.unpack_from("<10I", d, shoff + i * shentsize) for i in range(shnum)]
    symtab = next(h for h in headers if h[1] == SHT_SYMTAB)
    for at in range(symtab[4] + symtab[7] * 16, symtab[4] + symtab[5], 16):
        start = headers[symtab[6]][4] + struct.unpack_from("<I", d, at)[0]
        if d[start:d.index(0, start)].decode("latin1") in functions:
            d[at + 12] = STB_GLOBAL << 4 | d[at + 12] & 0xF
    path.write_bytes(d)


def symbol_names(path: Path, names: list[Path], members: str | None) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """(symbol, name) of the symbols of the object listed in `names`, those of them that it
    defines though another object holds them, and those that it holds for the others
    (module docstring)."""
    present, pairs, elsewhere, held, lines = read_symbols(path), [], [], [], {}
    for file in names:
        for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
            words = line.split("#")[0].split()
            if not words:
                continue
            if len(words) not in (2, 3, 4) or words[2:3] not in ([], ["extern"]):
                sys.exit(f"{file}:{number}: expected <object symbol> <name> [extern [<object>]]")
            lines[words[0]] = words
    for words in lines.values():
        if words[0] not in present:
            continue
        name = words[1]
        match = re.fullmatch(members, name) if members else None
        if match and match.re.groups and match.group(1):
            name = match.group(1)
        pairs.append((words[0], name))
        if words[2:] and present[words[0]]:
            (held if words[3:] == [path.name.split(".")[0]] else elsewhere).append(words[0])
    return pairs, elsewhere, held


def main() -> None:
    # Metrowerks drivers warn and stop without it; includes come from -I flags
    os.environ.setdefault("MWCIncludes", ".")
    argv = sys.argv[1:]
    renames = []
    dropped = []
    externs = []
    unaligned = False
    linkonce = False
    cwd = None
    depfile = None
    depfile_mw = False
    aligns = []
    e_flags = None
    members = None
    names = []
    static_init = None
    unused = None
    detached = None
    while argv and argv[0] in ("--rename-section", "--drop-function", "--extern-function",
                               "--unaligned-words",
                               "--linkonce-symbols", "--cwd", "--depfile", "--depfile-mw",
                               "--section-align",
                               "--e-flags", "--plain-members", "--symbol-names", "--static-init", "--unused-function",
                               "--detached-section"):
        if argv[0] in ("--unaligned-words", "--linkonce-symbols"):
            unaligned = unaligned or argv[0] == "--unaligned-words"
            linkonce = linkonce or argv[0] == "--linkonce-symbols"
            argv = argv[1:]
            continue
        if len(argv) < 2 or not argv[1]:
            sys.exit(f"compile.py: {argv[0]}: value missing")
        if argv[0] == "--drop-function":
            dropped.append(argv[1])
        elif argv[0] == "--extern-function":
            externs.append(argv[1])
        elif argv[0] in ("--depfile", "--depfile-mw"):
            depfile = Path(argv[1]).resolve()
            depfile_mw = argv[0] == "--depfile-mw"
        elif argv[0] == "--section-align":
            if not re.fullmatch(r"\.?[\w.]+=\d+", argv[1]):
                sys.exit(f"compile.py: --section-align {argv[1]}: expected <name>=<n>")
            aligns.append(argv[1])
        elif argv[0] == "--e-flags":
            try:
                e_flags = int(argv[1], 16)
            except ValueError:
                sys.exit(f"compile.py: --e-flags {argv[1]}: expected a hexadecimal number")
        elif argv[0] == "--plain-members":
            members = argv[1]
        elif argv[0] == "--symbol-names":
            names.append(Path(argv[1]))
        elif argv[0] == "--static-init":
            static_init = argv[1]
        elif argv[0] == "--unused-function":
            unused = argv[1]
        elif argv[0] == "--detached-section":
            detached = argv[1]
        elif argv[0] == "--cwd":
            cwd = Path(argv[1])
            if not cwd.is_dir():
                sys.exit(f"compile.py: --cwd {argv[1]}: not a directory")
        elif "=" not in argv[1]:
            sys.exit(f"compile.py: --rename-section {argv[1]}: expected <old>=<new>")
        else:
            renames.append(argv[1])
        argv = argv[2:]
    if len(argv) < 3:
        sys.exit(__doc__)
    objcopy, out, command = argv[0], Path(argv[1]), argv[2:]
    out.parent.mkdir(parents=True, exist_ok=True)
    # Windows CreateProcess does not find a relative path written with '/'
    command[0] = str(Path(command[0]).resolve())
    if cwd:
        out = out.resolve()
        command = in_dir(command, Path(argv[1]), cwd)
    if depfile:
        # with -c (the command may start with a runner and the compiler's path); the
        # first step of --unaligned-words keeps every flag
        if "-c" not in command:
            sys.exit("compile.py: --depfile: the command needs -c")
        at = command.index("-c")
        if depfile_mw:
            raw = out.with_suffix(".d")
            command[at:at] = ["-gccdep", "-MD"]
        else:
            raw = depfile.with_name(depfile.name + ".raw")
            command[at:at] = ["-MD", "-MF", str(raw)]
    code = (compile_unaligned_words(command, out, cwd) if unaligned
            else subprocess.run(command, cwd=cwd).returncode)
    if code:
        sys.exit(code)
    if depfile:
        write_depfile(raw, depfile, Path(argv[1]).as_posix(), cwd, depfile_mw)
    elsewhere = []
    try:
        if linkonce:
            linkonce_symbols(out)
        args = [str(Path(objcopy).resolve()), "--wildcard", "--globalize-symbol=__sti__*"]
        if unaligned and restore_unaligned(out):
            args.append(f"--strip-symbol={UNALIGNED_LABEL}*")
        if names:
            pairs, elsewhere, held = symbol_names(out, names, members)
            if held:
                make_global(out, held)
            apart = detach(out, detached, held) if detached else []
            if detached and not apart:
                sys.exit(f"compile.py: --detached-section {detached}: {out} holds no symbol there "
                         "(fourth word of the lines of --symbol-names)")
            externs = externs + elsewhere
            for symbol, name in pairs:
                args += ["--redefine-sym", f"{symbol}={name}"]
                if symbol in apart:
                    args += ["--redefine-sym", f"{symbol}{DETACHED}={name}{DETACHED}"]
        if unused:
            dropped += [s for s, defined in read_symbols(out).items() if defined and re.fullmatch(unused, s)]
        if static_init:
            found = [s for s, defined in read_symbols(out).items() if defined and s.startswith("__sinit_")]
            if len(found) != 1:
                sys.exit(f"compile.py: --static-init {static_init}: {len(found)} __sinit_ functions in {out}")
            args += ["--redefine-sym", f"{found[0]}={static_init}"]
        if externs:
            extern_functions(out, externs, elsewhere)
        if mark_dropped(out, dropped + externs):
            args += ["--remove-section", f"*{DROPPED}"]
        if members:
            for symbol, plain in plain_members(out, members):
                args += ["--redefine-sym", f"{symbol}={plain}"]
        if aligns:
            align_sections(out, aligns)
        for rename in renames:
            # an empty section of the old name is removed above, not renamed
            args += ["--rename-section", rename if "," in rename else f"{rename},alloc,load,data,contents"]
        subprocess.run(args + [str(out)], check=True)
        if e_flags is not None:
            with open(out, "r+b") as f:
                endian = "<I" if f.read(6)[5] == 1 else ">I"  # EI_DATA
                f.seek(0x24)  # e_flags of a 32-bit ELF header
                f.write(struct.pack(endian, e_flags))
    except BaseException:
        # never leave the compiler's raw object behind as an up-to-date output
        out.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    main()
