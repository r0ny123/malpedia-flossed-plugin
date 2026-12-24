from collections.abc import Iterator

from ghidra.program.model.data import StringDataInstance
from ghidra.program.util import DefinedStringIterator

UNREADABLE = StringDataInstance.UNKNOWN_DOT_DOT_DOT


class GhidraBackend:
    """jump_to is missing on purpose, Ghidra's table navigates by itself."""

    def __init__(self, program):
        self._program = program
        self.addresses = {}

    def Strings(self) -> Iterator[tuple[int, str, str]]:
        for data in DefinedStringIterator.forProgram(self._program):
            instance = StringDataInstance.getStringDataInstance(data)
            try:
                text = instance.getStringValue()
            except UnicodeDecodeError:
                continue  # half a surrogate pair, from UTF-32 or CESU-8
            if text == UNREADABLE and instance.getStringRepresentation(True) == UNREADABLE:
                continue  # a string with this text would be in quotes
            if text:
                position = len(self.addresses)
                self.addresses[position] = data.getMinAddress()
                yield position, str(instance.getCharsetName()), str(text)
