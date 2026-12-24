#!/usr/bin/env python3
"""Check the prototypes of the functions declared or defined in the C sources.

Every C/C++ source of src/ (subfolders included) is read for the declarations (`extern T f(...);`) and the
definitions (`T f(...) {`) of address-named functions (`func_XXXXXXXX`, with the
`_<module>` suffix of the overlays) and system imports (`sce*`). Reported:

  - a function declared with different argument counts in different files, or with a
    count different from its C definition;
  - a function declared with return or argument types that the code does not treat
    the same way: size (8, 16, 32 or 64 bits), signedness below 32 bits (the
    extension differs), float against integer, void against a value. Types of one
    size and register class (s32, u32, int, pointers, enums) count as one: they do
    not change how the value is passed. Typedefs are resolved in the file that uses
    them (and in include/); a type not resolved is not compared. Integer and float
    arguments are compared each in their own order (floats go to $f12 and up
    whatever their rank). Each one is compared with the C definition when there is
    one, else with the first declaration. A difference is not always a mistake: a
    caller may match only with the type it declares (the declared type changes its
    code), so check with a build before aligning one, and keep the cases that must
    stay in the baseline (--save);
  - a declaration or definition with fewer integer arguments than the function
    reads (argument registers $a0-$a3, $t0-$t3 read before written anywhere in the
    function, see batch_units.Callees.reads): the missing ones are passed without
    being written in the C. That count is a lower bound (unused arguments are not
    seen); variadic functions are skipped; a struct returned by value counts one more
    (its result address is passed first, in $a0);
  - a declaration without a prototype (`T f();`): the call shows no arguments.

The functions already in C are read from the built ELF: run it after a build that
matches (`ninja` ends with OK), or the counts come from the wrong code. The other
modules of decomp.toml built for the version (overlays) are read too: their
assembly and their ELF, so that calls between modules are checked.

Known problems can be set aside: `--save` writes the current ones as the baseline
(build/<version>/prototypes_base.txt); later runs print every problem but report
as new, and fail on, only those not in the baseline. A problem is identified by its
first line, without line numbers.

Usage (from the project):
  python tools/psp/prototypes.py          # list the problems, fail on new ones
  python tools/psp/prototypes.py --save   # save the current problems as the baseline
"""

import argparse
import collections
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import project
from batch_units import Callees, Config
from unit_candidates import read_functions

NAME = r"(func_[0-9A-F]{8}(?:_\w+)?|sce\w+)"
# `extern T f(args);`, `extern "C" T f(args) {` or `T f(args) {`, one per line
PROTO = re.compile(r"^(?:extern\s+(?:\"C\"\s+)?)?((?:const\s+|unsigned\s+|signed\s+)?\w+[\s\*]*?)\s*\b" + NAME
                   + r"\(([^()]*)\)\s*([;{])", re.M)
FLOAT = re.compile(r"^(?:const\s+)?(float|f32)\b(?![\s\w]*\*)")
# The Allegrex FPU is single precision: a double goes in a pair of integer registers
DOUBLE = re.compile(r"^(?:const\s+)?(double|f64)\b(?![\s\w]*\*)")


# `typedef T Name;` (no braces nor parentheses), one per statement
TYPEDEF_SIMPLE = re.compile(r"\btypedef\s+([^{}();]*?)\s*\b(\w+)\s*;")
# Classes of the base types: how a value of that type is passed and extended
BASE_CLASS = {
    "void": "void",
    "char": "char",  # signedness depends on the compiler: compared by size only
    "s8": "s8", "signed char": "s8",
    "u8": "u8", "unsigned char": "u8", "bool": "u8",
    "s16": "s16", "short": "s16", "signed short": "s16", "short int": "s16",
    "u16": "u16", "unsigned short": "u16", "unsigned short int": "u16",
    "s32": "w32", "int": "w32", "signed": "w32", "signed int": "w32", "long": "w32",
    "long int": "w32", "u32": "w32", "unsigned": "w32", "unsigned int": "w32",
    "unsigned long": "w32", "size_t": "w32",
    "s64": "w64", "u64": "w64", "long long": "w64", "unsigned long long": "w64",
    "f32": "f32", "float": "f32", "f64": "f64", "double": "f64",
}
SIZE = {"char": 8, "s8": 8, "u8": 8, "s16": 16, "u16": 16}


def type_class(t: str, typedefs: dict[str, str], aggregates: set[str], depth: int = 0) -> str | None:
    """Class of a C type (BASE_CLASS values, "agg" for a struct by value), None if not known."""
    t = re.sub(r"\b(const|volatile|register|static|extern|inline)\b", " ", t)
    if "*" in t or "[" in t:
        return "w32"
    t = " ".join(t.split())
    if t in BASE_CLASS:
        return BASE_CLASS[t]
    if t.startswith("enum "):
        return "w32"
    if t.startswith(("struct ", "union ")) or t in aggregates:
        return "agg"
    if t in typedefs and depth < 8:
        return type_class(typedefs[t], typedefs, aggregates, depth + 1)
    return None


def same_class(a: str | None, b: str | None) -> bool:
    if a is None or b is None or a == b:
        return True
    # plain char against s8 or u8: the signedness of char is not known here
    return "char" in (a, b) and SIZE.get(a) == SIZE.get(b) == 8


def param_type(param: str) -> str:
    """Type of a parameter: `char *p` -> `char *`, `s32` -> `s32`."""
    p = param.replace("*", " * ").split()
    if len(p) > 1 and re.fullmatch(r"\w+", p[-1]) and p[-1] not in BASE_CLASS \
            and " ".join(p[:-1]) not in ("unsigned", "signed", "long", "short", "struct", "union", "enum",
                                         "const struct", "const union", "const enum") \
            and p[-1] not in ("int", "char", "long", "short"):
        p = p[:-1]
    return " ".join(p)


def read_typedefs(text: str) -> dict[str, str]:
    return {m.group(2): m.group(1) for m in TYPEDEF_SIMPLE.finditer(text)}


TYPEDEF_AGGREGATE = re.compile(r"\btypedef\s+(?:struct|union)\b[^{;]*\{")


def aggregate_names(text: str) -> set[str]:
    """Names of the `typedef struct { ... } Name;` (and union) types of a source."""
    names = set()
    for m in TYPEDEF_AGGREGATE.finditer(text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        name = re.match(r"\s*(\w+)\s*;", text[i:])
        if name:
            names.add(name.group(1))
    return names


class Proto:
    def __init__(self, ret: str, params: str, path: Path, line: int, definition: bool,
                 aggregates: set[str] = frozenset(), typedefs: dict[str, str] | None = None):
        self.ret = " ".join(ret.split()).replace(" *", "*")
        p = params.strip()
        self.known = p != ""  # `f()` in C: no prototype
        self.params = [] if p in ("", "void") else [x.strip() for x in p.split(",")]
        self.path, self.line, self.definition = path, line, definition
        # a struct returned by value: its address comes first, in $a0
        self.hidden = "*" not in self.ret and (self.ret in aggregates
                                               or re.match(r"(struct|union)\b", self.ret) is not None)
        typedefs = typedefs or {}
        self.ret_class = type_class(self.ret, typedefs, aggregates)
        self.param_classes = [type_class(param_type(x), typedefs, aggregates) if x != "..." else "..."
                              for x in self.params]
        self.int_classes = [c for c in self.param_classes if c not in ("f32", "...")]
        self.float_classes = [c for c in self.param_classes if c == "f32"]

    @property
    def count(self) -> int:
        return len(self.params)

    @property
    def int_count(self) -> int:
        """Integer registers taken by the arguments, with the hidden result address
        of a struct returned by value first. Floats go to $f12 and up; a 64-bit
        value (long long, double) takes an aligned pair: $a2-$a3 after one 32-bit
        argument, $a1 left unused."""
        n = int(self.hidden)
        for x, c in zip(self.params, self.param_classes):
            if FLOAT.match(x) or x == "...":
                continue
            if DOUBLE.match(x) or c in ("w64", "f64"):
                n += n % 2 + 2
            else:
                n += 1
        return n

    def where(self) -> str:
        return f"{self.path.relative_to(project.ROOT).as_posix()}:{self.line}"

    def text(self, name: str) -> str:
        return f"{self.ret} {name}({', '.join(self.params) or 'void'})"


def read_protos(src_dir: Path, include_dir: Path | None = None) -> dict[str, list[Proto]]:
    protos = collections.defaultdict(list)
    common_typedefs, common_aggregates = {}, set()
    for path in sorted(include_dir.rglob("*.h")) if include_dir and include_dir.exists() else []:
        text = path.read_text(encoding="utf-8", errors="replace")
        common_typedefs.update(read_typedefs(text))
        common_aggregates |= aggregate_names(text)
    for path in sorted(src_dir.rglob("*.c*")):
        text = path.read_text(encoding="utf-8")
        aggregates = common_aggregates | aggregate_names(text)
        typedefs = common_typedefs | read_typedefs(text)
        for m in PROTO.finditer(text):
            if m.group(1).strip() in ("return", "else"):
                continue
            line = text.count("\n", 0, m.start()) + 1
            protos[m.group(2)].append(Proto(m.group(1), m.group(3), path, line, m.group(4) == "{",
                                            aggregates, typedefs))
    return protos


def type_mismatches(name: str, known: list[Proto], ref: Proto | None) -> list[str]:
    """Return or argument types handled differently by the code (same argument count)."""
    ref = ref or known[0]
    errors = []
    # Floats go to $f12 and up whatever their rank: integer and float arguments are
    # compared each in their own order
    n_int, n_float = len(ref.int_classes), len(ref.float_classes)
    if any(len(p.int_classes) != n_int or len(p.float_classes) != n_float for p in known):
        return [f"{name}: float and integer arguments differ\n" + "\n".join(
            f"  {p.where()}: {p.text(name)}{'  (definition)' if p.definition else ''}" for p in known)]
    slots = [("return type", lambda p: p.ret_class)] + [
        (f"integer argument {i + 1} type", lambda p, i=i: p.int_classes[i]) for i in range(n_int)] + [
        (f"float argument {i + 1} type", lambda p, i=i: p.float_classes[i]) for i in range(n_float)]
    for what, get in slots:
        bad = [p for p in known if p is not ref and not same_class(get(p), get(ref))]
        if bad:
            lines = [f"  {p.where()}: {p.text(name)}{'  (definition)' if p.definition else ''}"
                     for p in [ref] + bad]
            errors.append(f"{name}: {what}s differ\n" + "\n".join(lines))
    return errors


def check(protos: dict[str, list[Proto]], callees: Callees | None) -> list[str]:
    errors = []
    for name, ps in sorted(protos.items()):
        known = [p for p in ps if p.known]
        defs = [p for p in known if p.definition]
        counts = {p.count for p in known}
        if len(counts) > 1:
            ref = defs[0] if defs else None
            lines = [f"  {p.where()}: {p.text(name)}{'  (definition)' if p.definition else ''}"
                     for p in known if ref is None or p.count != ref.count or p is ref]
            errors.append(f"{name}: argument counts differ\n" + "\n".join(lines))
        elif len(known) > 1:
            errors += type_mismatches(name, known, defs[0] if defs else None)
        if callees and name.startswith("func_"):
            low = callees.reads(name)
            for p in known:
                if low is not None and p.int_count < low:
                    errors.append(f"{name}: {p.where()} has {p.int_count} integer argument(s), "
                                  f"the function reads {low}")
        errors += [f"{name}: {p.where()} declared without a prototype" for p in ps if not p.known]
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default=project.DEFAULT_VERSION)
    ap.add_argument("--module", default=project.DEFAULT_MODULE)
    ap.add_argument("--save", action="store_true", help="save the current problems as the baseline")
    args = ap.parse_args()

    protos = read_protos(project.ROOT / "src", project.ROOT / "include")
    cfg = Config(args.version, args.module)
    funcs = read_functions(sorted(project.asm_dir(cfg.version, cfg.module).glob("text*.s")))
    callees = Callees(cfg, funcs)
    # Other modules built for this version: their functions, read the same way
    for name in project.MODULES:
        elf = project.build_dir(cfg.version) / f"{name}.elf"
        if name == cfg.module or not elf.exists():
            continue
        other_funcs = read_functions(sorted(project.asm_dir(cfg.version, name).glob("text*.s")))
        other = Callees(SimpleNamespace(version=cfg.version, module=name, objdump=cfg.objdump), other_funcs)
        for fname, ins in other.ins.items():
            callees.ins.setdefault(fname, ins)
    callees.extern = {n: max(p.count for p in ps if p.known) for n, ps in protos.items()
                      if n.startswith("sce") and any(p.known for p in ps)}
    errors = check(protos, callees)
    base_path = project.build_dir(cfg.version) / "prototypes_base.txt"
    if args.save:
        base_path.parent.mkdir(parents=True, exist_ok=True)
        base_path.write_text("".join(f"{problem_key(e)}\n" for e in errors), encoding="utf-8")
        print(f"Saved {len(errors)} problem(s) to {base_path}")
        return 0
    base = set(base_path.read_text(encoding="utf-8").splitlines()) if base_path.exists() else set()
    new = [e for e in errors if problem_key(e) not in base]
    for e in errors:
        print(("NEW " if base and e in new else "") + e)
    n_decl = sum(len(v) for v in protos.values())
    print(f"{len(protos)} functions, {n_decl} declarations or definitions, {len(errors)} problem(s)"
          + (f", {len(new)} new since the baseline" if base else ""))
    return 1 if new else 0


def problem_key(error: str) -> str:
    """First line of a problem without line numbers: stays the same when lines move."""
    return re.sub(r"(\.\w+):\d+", r"\1", error.splitlines()[0])


if __name__ == "__main__":
    sys.exit(main())
