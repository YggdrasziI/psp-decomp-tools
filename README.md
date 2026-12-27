psp-decomp-tools
================

> [!IMPORTANT]
> AI Disclosure:
> AI was used for the following tasks:
> - Writing commentary (primarily translating into English and formatting).
> - Documenting and citing the various sources used in the project.
> - Writing code (C, C++, Python, etc.—I used it as a tool) and reviewing my own work (yes, some code was written by AI, but it was verified by a human; I didn't simply type "Claude, decompile this for me").

Shared tooling for matching decompilations of PSP games built with
[splat](https://github.com/ethteck/splat), GNU binutils and
[objdiff](https://github.com/encounter/objdiff). It is meant to be used as a git
submodule at `tools/psp/` of a project, next to
[decomp-tools](https://github.com/YggdrasziI/decomp-tools) at `tools/common/`, which
holds what does not depend on the platform (function comparison, report gate,
progress card, trace guard, checksum, ninja writer).

Projects using it:

- [mhfu-decomp](https://github.com/YggdrasziI/mhfu-decomp): Monster Hunter Freedom Unite
- [jd-tlf-decomp](https://github.com/YggdrasziI/jd-tlf-decomp): Jak and Daxter: The Lost Frontier

Setup
=====

```sh
git submodule add https://github.com/YggdrasziI/psp-decomp-tools.git tools/psp
git submodule add https://github.com/YggdrasziI/decomp-tools.git tools/common
python tools/common/check_traces.py --install-hooks
```

The tools find the project from the current directory upwards through a
`decomp.toml` (see `project.py` for every key):

```toml
title = "Game title"
versions = ["ULES01213"]

[modules.boot]
file = "BOOT.BIN"          # orig/<version>/BOOT.BIN
splat = "splat.boot.yaml"  # config/<version>/splat.boot.yaml
relocatable = false        # true for a PRX
```

Tools
=====

| Tool | Purpose |
|---|---|
| `prx.py` | Minimal reader for PSP modules: PRX (type 0xFFA0) and static executables (`BOOT.BIN`) |
| `prx_info.py` | Print headers, sections, module info, imports and relocations of a module |
| `prx_symbols.py` | splat symbols proven by the module tables: imports named from their NID, exports |
| `prx_reloc.py` | Move PRX segment-relative references to absolute form and back (splat, then the build) |
| `reloc_overrides.py` | `MIPS_NONE` overrides for constants spimdisasm mistook for addresses (PRX only) |
| `vfpu_words.py`, `assemble.py` | Assemble splat output with GNU as: VFPU and Allegrex-only instructions become `.word` |
| `compile.py` | Run a compiler, then drop empty allocated sections; `--extern-function`: compile a function for what the compiler learns from it, link the one of another object; `--depfile`: header dependencies for ninja (GCC `-MD`; `--depfile-mw` for a Metrowerks compiler), also for a compiler run in another directory or under WSL |
| `linux32_cc.py` | Run a 32-bit Linux GCC (the psp-gcc archives of decomp.me): directly on Linux, through WSL on Windows with the files sent through a temporary directory there |
| `detached.py` | object with one section of a unit, for the link of another module: the virtual tables of an overlay that the game keeps in the main program; the addresses come from the linked overlay (`compile.py --detached-section` marks the symbols) |
| `splat_ext/` | splat segment types `init`, `ctor`, `vtables` and `fill` (`extensions_path`): the static initialiser of a Metrowerks C++ file and its entry in the list of the start-up code, and the virtual tables of its classes, linked from the C++ unit; `compile.py --static-init` names the function |
| `link.py` | Run GNU ld on a splat script with short object names: same ELF, 6 to 10 times faster on modules of 1,400 to 2,700 objects, where ld spends its time comparing long paths |
| `lmgr_patch.py` | Let Metrowerks compilers run natively on Windows (FLEXlm checkout stubbed, as wibo does); applied by `download_tool.py` |
| `compiler_probe.py` | Compile a probe file and compare its `func_XXXXXXXX` functions with the original |
| `find_functions.py`, `library_sweep.py` | Find the functions of a compiled object in the original by content; compile a whole library directory and count the identical functions (score of a compiler, flag set or source revision); `--inline <lo> <hi>` also scores the inline functions and template instances (`.gnu.linkonce.t.*`) |
| `gcc_sched_scan.py`, `gcc_sched_build.sh` | Find a retail GCC's instruction latencies: one compiler per variant of the scheduling description, each scored with `library_sweep.py` |
| `gcc_rtl_trace.py` | Scheduler trace, register dispositions or any RTL pass dump of one function (GCC) |
| `unit_candidates.py`, `tu_ends.py` | Find the next functions to decompile and translation-unit ends |
| `clone_units.py` | Find the functions still in assembly whose code is that of a function already in C apart from its symbols, and write their sources from that unit's source with the symbols renamed |
| `batch_units.py` | Decompile small functions in batches (m2c drafts, tail-call forwarders), keep the matching ones as units (`[batch]` in `decomp.toml`) |
| `prototypes.py` | Check that the C sources give each function one argument count, no fewer than it reads, and no unprototyped declarations |
| `ghidra_sync.py`, `ghidra/SyncSymbols.java` | Push the splat symbols to a Ghidra project (ghidra-allegrex) headless |
| `download_tool.py`, `get_platform.py` | Build helpers; `download_tool.py pspdecrypt <tag>` fetches the EBOOT decrypter for a project's extract script |
| `nids.txt` | NID → function name, extracted from PPSSPP's HLE tables (`prx_symbols.py --ppsspp`) |
| `probes/` | Compiler probe sources |

Provenance
==========

- `get_platform.py` and `download_tool.py` come from
  [Yotona/twewy](https://github.com/Yotona/twewy) (CC0-1.0), modified.
- `nids.txt` holds only the NID → name facts from PPSSPP's `Core/HLE/*.cpp`
  (GPL-2.0-or-later), no code.
- `vfpu_words.py` follows the idea of sotn-decomp's `tools/pspas` (AGPL-3.0), written
  from scratch; the HI16/LO16 pairing of `prx_reloc.py` follows the behaviour of
  PPSSPP's `ElfReader::LoadRelocations`, written from scratch.
- [pspdecrypt](https://github.com/John-K/pspdecrypt) (GPL-3.0) is only downloaded by
  `download_tool.py` and run as a program; none of its code is in this repository.
- Everything else is original work released under CC0-1.0 (`LICENSE`).
