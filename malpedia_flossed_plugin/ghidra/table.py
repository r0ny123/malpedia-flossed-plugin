import time

from docking.widgets.table import TableSortState
from ghidra.app.tablechooser import AddressableRowObject, ColumnDisplay, TableChooserDialog
from ghidra.program.model.address import Address
from ghidra.program.model.mem import MemoryBlock
from java.lang import Boolean, Class, Comparable, Double, Integer, Long, Object, String, Void
from java.lang.invoke import MethodHandleProxies, MethodHandles, MethodType
from java.lang.reflect import InvocationHandler, Method, Proxy
from java.util import Arrays, Comparator, IdentityHashMap, Objects
from java.util.function import Consumer
from javax.swing import SwingUtilities, ToolTipManager
from jpype import JArray, JDouble, JImplements, JInt, JLong, JOverride

from ..core.lookup import MAX_FIELD
from ..core.strings import Row, preview, printable

signature = MethodType.methodType
LOOKUP = MethodHandles.publicLookup()
OBJECT, OBJECTS, METHOD = Object.class_, JArray(Object).class_, Method.class_
INVOKE = signature(OBJECT, OBJECT, METHOD, OBJECTS)
COMPARE = LOOKUP.findStatic(
    Integer.class_, "compare", signature(Integer.TYPE, Integer.TYPE, Integer.TYPE)
)


@JImplements(InvocationHandler)
class Header:
    def __init__(self, name: str, kind):
        self._answers = {"getColumnName": name, "getColumnClass": kind.class_}

    @JOverride
    def invoke(self, proxy, method, arguments):
        return self._answers.get(str(method.getName()))


def _column(name: str, kind, value, rows: list[Row], positions):
    """Return a ColumnDisplay that sorts and filters without a call to Python for every cell.

    That would take 100 times longer, and a class for it would have to be written in Java.
    """
    if name == "String":
        # escaping takes long, so equal texts share it
        texts = {row.text: row for row in rows}
        texts = {text: value(row) for text, row in texts.items()}
        values = [texts[row.text] for row in rows]
    else:
        values = [value(row) for row in rows]
    order = {value: rank for rank, value in enumerate(sorted(set(values)))}
    ranks = [order[value] for value in values]
    if kind is String:
        texts = {text: String(text) for text in set(values)}
        cells = JArray(String)([texts[text] for text in values])
    else:
        cells = JArray(JDouble if kind is Double else JInt)(values)

    header = LOOKUP.findVirtual(InvocationHandler.class_, "invoke", INVOKE)
    handler = header.bindTo(InvocationHandler @ Header(name, kind))
    get_value = ColumnDisplay.class_.getMethod("getColumnValue", AddressableRowObject.class_)
    cell = _without_self(_element(cells, positions))
    handler = _answer(get_value, cell, handler)
    rank = _element(JArray(JInt)(ranks), positions)
    compare = _without_self(MethodHandles.filterArguments(COMPARE, 0, rank, rank))
    handler = _answer(Comparator.class_.getMethod("compare", OBJECT, OBJECT), compare, handler)
    return _proxies(handler, ColumnDisplay)()


def _position(positions):
    get = LOOKUP.findVirtual(IdentityHashMap.class_, "get", signature(OBJECT, OBJECT))
    return get.bindTo(positions)


def _element(array, positions):
    """Return a handle that finds the element of the array for a row."""
    getter = MethodHandles.arrayElementGetter(array.getClass()).bindTo(array)
    position = _position(positions).asType(signature(Integer.TYPE, OBJECT))
    return MethodHandles.filterReturnValue(position, getter)


def _without_self(answer):
    return MethodHandles.dropArguments(answer, 0, OBJECT)


def _answer(method, answer, otherwise):
    """Return a handler that lets answer, given the proxy as well, reply to the method."""
    answer = answer.asSpreader(OBJECTS, answer.type().parameterCount() - 1)
    answer = answer.asType(signature(OBJECT, OBJECT, OBJECTS))
    equals = LOOKUP.findVirtual(METHOD, "equals", signature(Boolean.TYPE, OBJECT))
    is_method = equals.bindTo(method).asType(signature(Boolean.TYPE, METHOD))
    return MethodHandles.guardWithTest(
        MethodHandles.dropArguments(is_method, 0, OBJECT),
        MethodHandles.dropArguments(answer, 1, METHOD),
        otherwise,
    )


def _proxies(handler, *interfaces):
    """Return a function that makes objects whose calls the handler answers."""
    handler = MethodHandleProxies.asInterfaceInstance(InvocationHandler.class_, handler)
    kinds = JArray(Class)([interface.class_ for interface in interfaces])
    loader = interfaces[0].class_.getClassLoader()
    return lambda: Proxy.newProxyInstance(loader, kinds, handler)


def _items(places: list[tuple[MemoryBlock, int]]) -> tuple[list, IdentityHashMap]:
    """Return the rows for Ghidra, all Java, and the position of each.

    They look up their address every time, because the block may be moved.

    Ghidra compares the rows themselves where the sorted columns are equal. They keep the order
    of the addresses if the highest comes first.
    """
    positions = IdentityHashMap(2 * len(places))
    position = _position(positions)
    number = position.asType(signature(Integer.TYPE, OBJECT))
    same = LOOKUP.findStatic(Objects.class_, "equals", signature(Boolean.TYPE, OBJECT, OBJECT))
    compare = MethodHandles.filterArguments(COMPARE, 0, number, number)
    swapped = JArray(JInt)([1, 0])
    blocks, offsets = zip(*places, strict=True) if places else ((), ())
    start = LOOKUP.findVirtual(MemoryBlock.class_, "getStart", signature(Address.class_))
    start = MethodHandles.filterReturnValue(_element(JArray(MemoryBlock)(blocks), positions), start)
    offset = _element(JArray(JLong)(offsets), positions)
    add = LOOKUP.findVirtual(Address.class_, "add", signature(Address.class_, Long.TYPE))
    address = MethodHandles.permuteArguments(
        MethodHandles.filterArguments(add, 0, start, offset),
        signature(Address.class_, OBJECT),
        JArray(JInt)([0, 0]),
    )
    handler = MethodHandles.empty(INVOKE)
    for owner, name, answer in (
        (Object, "hashCode", number),
        (Object, "equals", MethodHandles.filterArguments(same, 0, position, position)),
        (AddressableRowObject, "getAddress", address),
        (
            Comparable,
            "compareTo",
            MethodHandles.permuteArguments(compare, compare.type(), swapped),
        ),
    ):
        parameters = [OBJECT] * (answer.type().parameterCount() - 1)
        handler = _answer(owner.class_.getMethod(name, *parameters), answer, handler)
    make = _proxies(handler, AddressableRowObject, Comparable)
    items = [make() for _ in places]
    for at, item in enumerate(items):
        positions.put(item, Integer(at))
    return items, positions


def _names(names: tuple[str, ...]) -> str:
    return preview(", ".join(sorted(names)), MAX_FIELD)


def _text(row: Row) -> str:
    text = printable(row.text[:MAX_FIELD])
    return text if len(row.text) <= MAX_FIELD else text + " …"


COLUMNS = (
    ("String", String, _text),
    ("Families", Integer, lambda row: row.family_count),
    ("Score", Double, lambda row: row.score),
    ("Tags", String, lambda row: _names(row.match.tags) if row.match else ""),
    ("Family names", String, lambda row: _names(row.match.families) if row.match else ""),
    ("Type", String, lambda row: row.type),
)
WIDTHS = {
    "Location": 100,
    "String": 335,
    "Families": 80,
    "Score": 85,
    "Tags": 90,
    "Family names": 220,
    "Type": 85,
}


def show(dialog, rows: list[Row], places: list, is_cancelled) -> None:
    rows = sorted(rows, key=lambda row: (row.score, len(row.text)), reverse=True)
    items, positions = _items([places[row.address] for row in rows])
    columns = [_column(*column, rows, positions) for column in COLUMNS]
    SwingUtilities.invokeAndWait(lambda: _set_up(dialog, columns))
    _add_all(dialog, items)
    # also cancelled if the program was closed; nothing can come between on Swing's thread
    SwingUtilities.invokeAndWait(lambda: dialog.close() if is_cancelled() else dialog.show())
    # Ghidra restores the columns 250 ms after opening: evenly, until the user has resized one
    time.sleep(0.5)
    if dialog.isShowing():
        SwingUtilities.invokeLater(lambda: _set_widths(dialog.getTable().getColumnModel()))


def _set_up(dialog, columns: list) -> None:
    for column in columns:
        dialog.addCustomColumn(column)
    table = dialog.getTable()
    # Ghidra's own text for the whole table hides the full text of a cell
    table.setToolTipText(None)
    ToolTipManager.sharedInstance().registerComponent(table)
    # Ghidra's hidden columns come before these or after, depending on its version
    score = table.getColumn("Score").getModelIndex()
    dialog.setPreferredSize(sum(WIDTHS.values()), 500)
    dialog.setSortState(TableSortState.createDefaultSortState(score, False))


def _add_all(dialog, items: list) -> None:
    """Loops in Java, which takes half the time of a call from Python for every row."""
    kind = signature(Void.TYPE, AddressableRowObject.class_)
    add = LOOKUP.findVirtual(TableChooserDialog.class_, "add", kind)
    consumer = MethodHandleProxies.asInterfaceInstance(Consumer.class_, add.bindTo(dialog))
    Arrays.asList(JArray(AddressableRowObject)(items)).forEach(consumer)


def _set_widths(model) -> None:
    columns = [model.getColumn(index) for index in range(model.getColumnCount())]
    current = [column.getPreferredWidth() for column in columns[1:]]
    if len(columns) == len(WIDTHS) and max(current) - min(current) < 50:
        for column in columns:
            column.setPreferredWidth(WIDTHS[str(column.getHeaderValue())])
