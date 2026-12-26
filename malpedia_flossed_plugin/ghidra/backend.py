from collections.abc import Iterator

from ghidra.program.model.data import StringDataInstance
from ghidra.program.util import DefinedStringIterator

UNREADABLE = StringDataInstance.UNKNOWN_DOT_DOT_DOT


class GhidraBackend:
    """jump_to is missing on purpose, Ghidra's table navigates by itself."""

    def __init__(self, program):
        self._program = program
        self.places = []

    def Strings(self) -> Iterator[tuple[int, str, str]]:
        """Numbers the strings. The place of each is a block and an offset, because blocks move."""
        memory, block = self._program.getMemory(), None
        for data in DefinedStringIterator.forProgram(self._program):
            instance = StringDataInstance.getStringDataInstance(data)
            try:
                text = instance.getStringValue()
            except UnicodeDecodeError:
                continue  # half a surrogate pair, from UTF-32 or CESU-8
            if text == UNREADABLE and instance.getStringRepresentation(True) == UNREADABLE:
                continue  # a string with this text would be in quotes
            if text:
                address = data.getMinAddress()
                if block is None or not block.contains(address):
                    block = memory.getBlock(address)
                self.places.append((block, address.subtract(block.getStart())))
                yield len(self.places) - 1, str(instance.getCharsetName()), str(text)
