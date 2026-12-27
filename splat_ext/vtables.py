"""splat segment type `vtables`: the `.vtables` section of a Metrowerks C++ object, the
virtual tables of its classes (compiled without RTTI: two zero words, then one function
address per virtual function; an entry of a pure virtual function is zero).

Use `.vtables` with the name of the C++ unit in the subsegments, `.vtables` in
`section_order` and `extensions_path` set to this folder. The compiler writes the table of
a class in every object that needs it: name the object that keeps it in the file given to
`compile.py --symbol-names` (`__vt__3Foo <name> extern <object>`).

The unit may be one of another module (an overlay whose tables are in the main program): its
name is then not that of a C++ segment of this split, and the linker script names the object
`<unit>.vtables.o` that detached.py writes."""
from pathlib import Path
from typing import Optional

from splat.segtypes.common.data import CommonSegData
from splat.util import options


class PSPSegVtables(CommonSegData):
    def out_path(self) -> Optional[Path]:
        if self.sibling:
            return super().out_path()
        return options.opts.src_path / self.dir / f"{self.name}.vtables"

    def get_linker_section(self) -> str:
        return ".vtables"

    def get_section_flags(self) -> Optional[str]:
        return "a"

    def configure_disassembler_section(self, disassembler_section) -> None:
        super().configure_disassembler_section(disassembler_section)
        section = disassembler_section.get_section()
        section.enableStringGuessing = False
        section.typeForOwnedSymbols = "s32"
