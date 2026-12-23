import ida_bytes
import ida_kernwin
import ida_nalt
import ida_strlist
import idautils

TYPES = {ida_nalt.STRTYPE_C: "ASCII", ida_nalt.STRTYPE_C_16: "UTF-16"}
# IDA 9.5 lists strings that are not in the bytes of the database, such as those of the decompiler
is_synthetic = getattr(ida_nalt, "is_synth_strtype", lambda strtype: False)


class IdaBackend:
    def Strings(self) -> list[tuple[int, str, str]]:
        """Collect C and UTF-16 strings; IDA's own defaults leave UTF-16 out."""
        options = ida_strlist.get_strlist_options()
        saved = list(options.strtypes), options.minlen
        ida_kernwin.show_wait_box("HIDECANCEL\nCollecting strings")
        try:
            options.strtypes = list(TYPES)
            options.minlen = 4
            return _read(idautils.Strings())
        finally:
            options.strtypes, options.minlen = saved
            # an open Strings window shows this list, and crashes IDA if it is only cleared
            ida_strlist.build_strlist()
            ida_kernwin.refresh_chooser("Strings")
            ida_kernwin.hide_wait_box()

    def jump_to(self, address: int) -> None:
        ida_kernwin.jumpto(address)


def _read(strings: idautils.Strings) -> list[tuple[int, str, str]]:
    # a third faster than iterating, which makes a Python object for every string
    found = []
    info = ida_strlist.string_info_t()
    for index in range(strings.size):
        if not ida_strlist.get_strlist_item(info, index):
            continue
        if is_synthetic(info.type):
            text = str(strings[index])
        else:
            content = ida_bytes.get_strlit_contents(info.ea, info.length, info.type)
            text = content.decode("utf-8", "replace") if content else ""
        found.append((info.ea, TYPES.get(info.type, ""), text))
    return found
