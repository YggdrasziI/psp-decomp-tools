#!/usr/bin/env python3
"""Run GNU ld on a splat linker script, giving it short object names.

ld finds the file of each `path/unit.o(.section);` statement by comparing the path
with that of every input file, one by one. A splat script names thousands of objects
that all start with the same long directory, so nearly all of the link time goes into
those comparisons (measured with ld 2.40: more than 90 % of the samples).

This wrapper hard-links each object as `<short id>/<same file name>` in a temporary
directory next to the output and links from there with the same statements in the same
order. Two paths now differ at their first characters. The file name is kept because ld
writes it in the symbol table: the ELF is the same as without the wrapper. The real
paths are put back in the map file and in the messages of ld.

It also gives each `(NOLOAD)` output section (`.bss`) the current address as its start:
without an address, ld moves the start up to the largest alignment of the objects inside.
The linker of Metrowerks does not: a `.bss` section declared aligned on 128 can start
on 16, with its objects aligned one by one.

usage: link.py <ld> <script> <map> <output> [ld arguments...]
Files given with `-T` in the ld arguments are relative to the current directory.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# No a, e, i, l, n, o, u: the ids never spell a reserved Windows name (con, nul, com1...).
DIGITS = "0123456789bcdfghjkmpqrstvwxyz"
OBJECT = re.compile(r"^(\s*)([^\s()*]+\.o)(?=\()", re.MULTILINE)
NOLOAD = re.compile(r"^(\s*\.\w+) \(NOLOAD\) :", re.MULTILINE)
SHORT = re.compile(rf"(?<![\w./\\-])([{DIGITS}]+/[^\s():]+\.o)\b")


def short_id(index: int) -> str:
    """Base 29, lowest digit first, so that neighbours differ at the first character."""
    out = ""
    while True:
        out += DIGITS[index % len(DIGITS)]
        index //= len(DIGITS)
        if not index:
            return out


def add_object(source: str, target: Path) -> None:
    target.parent.mkdir()
    try:
        os.link(source, target)
    except OSError:  # another drive, or a file system without hard links
        shutil.copyfile(source, target)


def main() -> int:
    if len(sys.argv) < 5:
        print(__doc__, file=sys.stderr)
        return 2
    ld, script, map_file, output = (Path(a) for a in sys.argv[1:5])
    args = sys.argv[5:]
    args = [str(Path(a).resolve()) if i and args[i - 1] == "-T" else a for i, a in enumerate(args)]

    # A new name each time: Windows can keep a deleted folder for a while (a file in it
    # still open in another program), and it cannot be created again until then.
    output.parent.mkdir(parents=True, exist_ok=True)
    for old in output.parent.glob(glob.escape(output.name) + ".*.link"):
        shutil.rmtree(old, ignore_errors=True)
    work = Path(tempfile.mkdtemp(prefix=output.name + ".", suffix=".link", dir=output.parent))
    short: dict[str, str] = {}

    def rename(m: re.Match) -> str:
        path = m.group(2)
        if path not in short:
            short[path] = f"{short_id(len(short))}/{path.replace(os.sep, '/').rsplit('/', 1)[-1]}"
            add_object(path, work / short[path])
        return m.group(1) + short[path]

    try:
        text = NOLOAD.sub(r"\1 . (NOLOAD) :", OBJECT.sub(rename, script.read_text()))
        (work / "script.ld").write_text(text, newline="\n")
        real = {v: k for k, v in short.items()}

        def restore(s: str) -> str:
            return SHORT.sub(lambda m: real.get(m.group(1), m.group(1)), s)

        result = subprocess.run(
            [str(ld.resolve()), "-T", "script.ld", *args, "-Map", "link.map", "-o", str(output.resolve())],
            cwd=work, capture_output=True, text=True, errors="replace")
        sys.stdout.write(restore(result.stdout))
        sys.stderr.write(restore(result.stderr))
        if (work / "link.map").is_file():
            map_file.write_text(restore((work / "link.map").read_text(errors="replace")), newline="\n")
        return result.returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
