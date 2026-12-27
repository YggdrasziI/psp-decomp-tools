"""splat segment type `init`: the `.init` section of a Metrowerks C++ object, the code that
builds the global objects of the file (`__sinit_<file>`), called through the `.ctor` list.

Use `.init` with the name of the C++ unit in the subsegments, `.init` in `section_order`
and `extensions_path` set to this folder. The section is disassembled as code."""
from typing import Optional

from splat.segtypes.common.asm import CommonSegAsm
from splat.segtypes.common.data import CommonSegData


class PSPSegInit(CommonSegData):
    def get_linker_section(self) -> str:
        return ".init"

    def get_section_flags(self) -> Optional[str]:
        return "ax"

    def scan(self, rom_bytes: bytes):
        CommonSegAsm.scan(self, rom_bytes)
