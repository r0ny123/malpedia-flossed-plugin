import ida_bytes
import ida_kernwin
import ida_nalt
import ida_strlist
import idautils

TYPES = {ida_nalt.STRTYPE_C: "ASCII", ida_nalt.STRTYPE_C_16: "UTF-16"}
CHUNK = 1 << 16
# IDA 9.4 and later list strings that are not in the bytes, such as those of the decompiler
is_synthetic = getattr(
    ida_nalt,
    "is_synth_strtype",
    lambda strtype: strtype == getattr(ida_nalt, "STRTYPE_DECOMP", None),
)


class IdaBackend:
    def Strings(self, is_cancelled=None) -> list[tuple[int, str, str]]:
        """Collect C and UTF-16 strings; IDA's own defaults leave UTF-16 out."""
        # the panel keeps these addresses even if a later lookup fails
        address_type = type("Address", (int,), {"__slots__": (), "base": ida_nalt.get_imagebase()})
        options = ida_strlist.get_strlist_options()
        saved = list(options.strtypes), options.minlen
        ida_kernwin.show_wait_box("HIDECANCEL\nCollecting strings")
        try:
            options.strtypes = list(TYPES)
            options.minlen = 4
            found = _read(idautils.Strings())
            return [(address_type(address), kind, text) for address, kind, text in found]
        finally:
            options.strtypes, options.minlen = saved
            try:
                if ida_kernwin.find_widget("Strings"):
                    # the window crashes IDA if it finds the list cleared
                    ida_strlist.build_strlist()
                    ida_kernwin.refresh_chooser("Strings")
                else:
                    # IDA builds it again when something needs it
                    ida_strlist.clear_strlist()
            finally:
                ida_kernwin.hide_wait_box()

    def jump_to(self, address: int) -> None:
        # starting the debugger may have moved the program
        ida_kernwin.jumpto(address + ida_nalt.get_imagebase() - address.base)


def _read(strings: idautils.Strings) -> list[tuple[int, str, str]]:
    # iterating makes a Python object for every string, which takes twice as long
    found = []
    info = ida_strlist.string_info_t()
    chunk, base = b"", 0
    for index in range(strings.size):
        if not ida_strlist.get_strlist_item(info, index):
            continue
        address, length, strtype = info.ea, info.length, info.type
        text = kind = ""
        if strtype == ida_nalt.STRTYPE_C:
            # a read takes longer than everything else about a string, so neighbours share one
            offset = address - base
            if not 0 <= offset <= len(chunk) - length:
                chunk, base, offset = _chunk(address, length), address, 0
            content = chunk[offset : offset + length].rstrip(b"\0")
            text = content.decode("ascii") if content.isascii() else ""
        if not text:
            if is_synthetic(strtype):
                text, kind = str(strings[index]), "derived"
            elif content := ida_bytes.get_strlit_contents(address, length, strtype):
                text = content.decode("utf-8", "replace")
        # the upper bits hold the encoding
        kind = TYPES.get(ida_nalt.get_str_type_code(strtype), kind)
        if kind == "ASCII" and not text.isascii():
            kind = ida_nalt.encoding_from_strtype(strtype) or kind
        found.append((address, kind, text))
    return found


def _chunk(address: int, length: int) -> bytes:
    return ida_bytes.get_bytes(address, max(CHUNK, length)) or b""
