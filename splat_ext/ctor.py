"""splat segment type `ctor`: the `.ctor` section of a Metrowerks C++ object, the address of
its `.init` function (see init.py)."""
from typing import Optional

from splat.segtypes.common.data import CommonSegData


class PSPSegCtor(CommonSegData):
    def get_linker_section(self) -> str:
        return ".ctor"

    def get_section_flags(self) -> Optional[str]:
        return "a"

    def configure_disassembler_section(self, disassembler_section) -> None:
        super().configure_disassembler_section(disassembler_section)
        section = disassembler_section.get_section()
        section.enableStringGuessing = False
        section.typeForOwnedSymbols = "s32"
        section.sizeForOwnedSymbols = 4
