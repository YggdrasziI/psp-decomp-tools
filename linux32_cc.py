#!/usr/bin/env python3
"""Run a 32-bit Linux GCC (the psp-gcc archives of decomp.me): directly on Linux,
through WSL on Windows.

  python tools/psp/linux32_cc.py <compiler dir> [flags...] -c -o <out.o> <source>

<compiler dir> holds `bin/psp-gcc`. On Windows, a 32-bit program cannot read the
Windows drives mounted in WSL (their 64-bit inode numbers make `stat` fail with
"Value too large for defined data type"). So the compiler is copied once to
`~/.cache/psp-decomp-tools/` of the default WSL distribution, and each compilation
runs in a temporary directory there: the source and the headers (`.h`, `.inc`) of the
`-I` directories go in through a tar on the standard input, the object comes back on
the standard output (its size on a first line), then the dependency file if `-MF <file>`
asks for one. The `-I` directories are under the current directory; a source
outside it is sent under its file name. A header elsewhere is not found. WSL needs the 32-bit C library (Debian, Ubuntu: `libc6:i386`).
"""

import io
import os
import subprocess
import sys
import tarfile
from pathlib import Path

DRIVER = "bin/psp-gcc"
# $1: compiler directory (WSL path), $2: its name; then the compiler's arguments.
# The copy is made beside its place and renamed, so parallel first runs are safe.
SCRIPT = """
set -e
from=$1; cache=$HOME/.cache/psp-decomp-tools; cc=$cache/$2; shift 2
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if [ ! -d "$cc" ]; then
    mkdir -p "$cache"
    new=$(mktemp -d "$cache/new.XXXXXX")
    cp -r "$from/." "$new"
    chmod -R u+rwx "$new"
    mv -T "$new" "$cc" 2>/dev/null || rm -rf "$new"
fi
cd "$work"
tar -xmf -
"$cc/bin/psp-gcc" "$@" -o .out.o >&2
wc -c < .out.o
cat .out.o
if [ -f .out.d ]; then cat .out.d; fi
"""


def relative(path: str) -> str:
    """`path` relative to the current directory, with slashes."""
    full = Path(path).resolve()
    root = Path.cwd().resolve()
    if not full.is_relative_to(root):
        sys.exit(f"linux32_cc.py: {path}: outside the current directory")
    return full.relative_to(root).as_posix()


def show(errors: bytes) -> None:
    """The compiler's messages, without its notice about link files of the SDK
    (`pspspecs`), which a compilation does not use."""
    for line in errors.decode("utf-8", errors="replace").splitlines():
        if line.strip() and "'pspspecs'" not in line:
            print(line, file=sys.stderr)


def through_wsl(folder: Path, args: list[str]) -> int:
    if args.count("-o") != 1 or args.count("-c") != 1:
        sys.exit("linux32_cc.py: the command needs one -c and one -o")
    at = args.index("-o")
    out = Path(args[at + 1])
    args = args[:at] + args[at + 2:]
    depfile = None
    if "-MF" in args:
        at = args.index("-MF")
        depfile = Path(args[at + 1])
        args[at + 1] = ".out.d"
    inside = Path(args[-1]).resolve().is_relative_to(Path.cwd().resolve())
    source = relative(args[-1]) if inside else Path(args[-1]).name
    files = {source: Path(args[-1])}
    for a in args:
        if a.startswith("-I") and len(a) > 2:
            for folder_, _, names in os.walk(relative(a[2:])):
                for name in names:
                    if name.endswith((".h", ".inc")):
                        path = Path(folder_, name)
                        files[path.as_posix()] = path
    args = [f"-I{relative(a[2:])}" if a.startswith("-I") and len(a) > 2 else a for a in args[:-1]]
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for name, path in files.items():
            tar.add(path, arcname=name)
    full = folder.resolve()
    linux = f"/mnt/{full.drive[0].lower()}{full.as_posix()[2:]}"
    result = subprocess.run(["wsl.exe", "-e", "sh", "-c", SCRIPT, "sh", linux, full.name, *args, source],
                            input=data.getvalue(), capture_output=True)
    show(result.stderr)
    if result.returncode == 0:
        size, _, rest = result.stdout.partition(b"\n")
        out.write_bytes(rest[:int(size)])
        if depfile:
            depfile.write_bytes(rest[int(size):])
    return result.returncode


def main() -> int:
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    folder, args = Path(sys.argv[1]), sys.argv[2:]
    if not (folder / DRIVER).exists():
        sys.exit(f"linux32_cc.py: no {DRIVER} in {folder}")
    if sys.platform == "win32":
        return through_wsl(folder, args)
    result = subprocess.run([str((folder / DRIVER).resolve()), *args], stderr=subprocess.PIPE)
    show(result.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
