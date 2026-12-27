"""splat segment type `fill`: a `pad` whose section is given with `linker_section_order`. splat
puts a `pad` in the section of the entry before it, which may be one that it inserted itself."""
from splat.segtypes.common.pad import CommonSegPad, LinkerEntryPad
from splat.util import log


class PSPSegFill(CommonSegPad):
    def get_linker_entries(self):
        if self.linker_section_order is None:
            log.error(f"segment {self.name}: type fill needs linker_section_order")
        entry = LinkerEntryPad(self)
        entry.section_order = self.linker_section_order
        return [entry]
