import time

from docking.widgets.table import TableSortState
from ghidra.app.tablechooser import AddressableRowObject, ColumnDisplay, TableChooserDialog
from ghidra.program.model.address import Address
from java.lang import Boolean, Class, Double, Integer, Object, String, Void
from java.lang.invoke import MethodHandleProxies, MethodHandles, MethodType
from java.lang.reflect import InvocationHandler, Method, Proxy
from java.util import Arrays, Comparator, IdentityHashMap
from java.util.function import Consumer
from javax.swing import SwingUtilities
from jpype import JArray, JDouble, JImplements, JInt, JOverride

from ..core.strings import Row, printable

signature = MethodType.methodType
LOOKUP = MethodHandles.publicLookup()
OBJECT, OBJECTS, METHOD = Object.class_, JArray(Object).class_, Method.class_
INVOKE = signature(OBJECT, OBJECT, METHOD, OBJECTS)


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
    values = [value(row) for row in rows]
    # equal values keep the order of the rows if the highest comes first
    order = sorted(range(len(rows) - 1, -1, -1), key=values.__getitem__)
    ranks = [0] * len(rows)
    for rank, position in enumerate(order):
        ranks[position] = rank
    if kind is String:
        texts = {text: String(text) for text in set(values)}
        cells = JArray(String)([texts[text] for text in values])
    else:
        cells = JArray(JDouble if kind is Double else JInt)(values)

    get = LOOKUP.findVirtual(IdentityHashMap.class_, "get", signature(OBJECT, OBJECT))
    position = get.bindTo(positions).asType(signature(Integer.TYPE, OBJECT))

    def element_of(array):
        getter = MethodHandles.arrayElementGetter(array.getClass()).bindTo(array)
        return MethodHandles.filterReturnValue(position, getter)

    integers = signature(Integer.TYPE, Integer.TYPE, Integer.TYPE)
    rank = element_of(JArray(JInt)(ranks))
    compare = LOOKUP.findStatic(Integer.class_, "compare", integers)
    compare = MethodHandles.filterArguments(compare, 0, rank, rank)
    header = LOOKUP.findVirtual(InvocationHandler.class_, "invoke", INVOKE)
    handler = header.bindTo(InvocationHandler @ Header(name, kind))
    get_value = ColumnDisplay.class_.getMethod("getColumnValue", AddressableRowObject.class_)
    handler = _answer(get_value, element_of(cells), handler)
    handler = _answer(Comparator.class_.getMethod("compare", OBJECT, OBJECT), compare, handler)
    return Proxy.newProxyInstance(
        ColumnDisplay.class_.getClassLoader(),
        JArray(Class)([ColumnDisplay.class_]),
        MethodHandleProxies.asInterfaceInstance(InvocationHandler.class_, handler),
    )


def _answer(method, answer, otherwise):
    """Return a handler that lets answer reply to calls of the method."""
    answer = answer.asSpreader(OBJECTS, answer.type().parameterCount())
    answer = answer.asType(signature(OBJECT, OBJECTS))
    equals = LOOKUP.findVirtual(METHOD, "equals", signature(Boolean.TYPE, OBJECT))
    is_method = equals.bindTo(method).asType(signature(Boolean.TYPE, METHOD))
    return MethodHandles.guardWithTest(
        MethodHandles.dropArguments(is_method, 0, OBJECT),
        MethodHandles.dropArguments(answer, 0, OBJECT, METHOD),
        otherwise,
    )


COLUMNS = (
    ("String", String, lambda row: printable(row.text[:1000])),
    ("Families", Integer, lambda row: row.family_count),
    ("Score", Double, lambda row: row.score),
    ("Tags", String, lambda row: ", ".join(sorted(row.match.tags)) if row.match else ""),
    (
        "Family names",
        String,
        lambda row: ", ".join(sorted(row.match.families)) if row.match else "",
    ),
    ("Type", String, lambda row: row.type),
)
WIDTHS = (100, 335, 80, 85, 90, 220, 85)


def show(dialog, rows: list[Row], addresses: dict) -> None:
    rows = sorted(rows, key=lambda row: (row.score, len(row.text)), reverse=True)
    items = [_item(addresses[row.address]) for row in rows]
    positions = IdentityHashMap(2 * len(rows))
    for position, item in enumerate(items):
        positions.put(item, Integer(position))
    for column in COLUMNS:
        dialog.addCustomColumn(_column(*column, rows, positions))
    table = dialog.getTable()
    # Ghidra's hidden columns come before these or after, depending on its version
    score = table.getColumn("Score").getModelIndex()
    dialog.setPreferredSize(sum(WIDTHS), 500)
    dialog.setSortState(TableSortState.createDefaultSortState(score, False))
    _add_all(dialog, items)
    dialog.show()
    # Ghidra restores the columns 250 ms after opening: evenly, until the user has resized one
    time.sleep(0.5)
    SwingUtilities.invokeLater(lambda: _set_widths(table.getColumnModel()))


def _item(address):
    """Return a row for Ghidra: an AddressableRowObject that is all Java."""
    return MethodHandleProxies.asInterfaceInstance(
        AddressableRowObject.class_, MethodHandles.constant(Address.class_, address)
    )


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
        for column, width in zip(columns, WIDTHS, strict=True):
            column.setPreferredWidth(width)
