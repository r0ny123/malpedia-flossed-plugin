import time

from docking.widgets.table import TableSortState
from ghidra.app.tablechooser import AddressableRowObject, TableChooserDialog
from java.lang import Double, Integer, String, Void
from java.lang.invoke import MethodHandleProxies, MethodHandles, MethodType
from java.util import Arrays
from java.util.function import Consumer
from javax.swing import SwingUtilities
from jpype import JArray, JImplements, JOverride

from ..core.strings import Row, printable


@JImplements("ghidra.app.tablechooser.AddressableRowObject")
class TableRow:
    def __init__(self, address, row: Row, position: int):
        self._address = address
        self.position = position
        self.row = row
        self.values = {}

    @JOverride
    def getAddress(self):
        return self._address

    @JOverride
    def hashCode(self):
        # undoes the mixing of java.util.HashMap, which then keeps the rows in this order
        return self.position ^ (self.position >> 16)

    @JOverride
    def equals(self, other):
        return self is other


@JImplements("ghidra.app.tablechooser.ColumnDisplay")
class Column:
    def __init__(self, name: str, kind, value):
        self._name = name
        self._kind = kind
        self._value = value

    def _value_of(self, item):
        if self._name not in item.values:
            item.values[self._name] = self._value(item.row)
        return item.values[self._name]

    @JOverride
    def getColumnName(self):
        return self._name

    @JOverride
    def getColumnClass(self):
        return self._kind.class_

    @JOverride
    def getColumnValue(self, item):
        return self._kind(self._value_of(item))

    @JOverride
    def compare(self, first, second):
        a, b = self._value_of(first), self._value_of(second)
        # without an order of our own, Ghidra puts equal rows in a random one
        return (a > b) - (a < b) or second.position - first.position

    @JOverride
    def equals(self, other):
        return self is other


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
    for column in COLUMNS:
        dialog.addCustomColumn(Column(*column))
    table = dialog.getTable()
    model = table.getModel()
    # some Ghidra versions put their hidden columns before these, some after
    score = [str(model.getColumnName(at)) for at in range(model.getColumnCount())].index("Score")
    dialog.setPreferredSize(sum(WIDTHS), 500)
    # Ghidra calls back into Python for every comparison. Rows that arrive in order need one each,
    # and none while they are being added to an unsorted table.
    dialog.setSortState(TableSortState.createUnsortedSortState())
    ordered = sorted(rows, key=lambda row: (row.score, len(row.text)), reverse=True)
    _add_all(dialog, [TableRow(addresses[row.address], row, at) for at, row in enumerate(ordered)])
    dialog.setSortState(TableSortState.createDefaultSortState(score, False))
    dialog.show()
    # Ghidra restores the columns 250 ms after opening: evenly, until the user has resized one
    time.sleep(0.5)
    SwingUtilities.invokeLater(lambda: _set_widths(table.getColumnModel()))


def _add_all(dialog, rows: list[TableRow]) -> None:
    """Loops in Java, which takes half the time of a call from Python for every row."""
    kind = MethodType.methodType(Void.TYPE, AddressableRowObject.class_)
    add = MethodHandles.publicLookup().findVirtual(TableChooserDialog.class_, "add", kind)
    consumer = MethodHandleProxies.asInterfaceInstance(Consumer.class_, add.bindTo(dialog))
    Arrays.asList(JArray(AddressableRowObject)(rows)).forEach(consumer)


def _set_widths(model) -> None:
    columns = [model.getColumn(index) for index in range(model.getColumnCount())]
    current = [column.getPreferredWidth() for column in columns[1:]]
    if len(columns) == len(WIDTHS) and max(current) - min(current) < 50:
        for column, width in zip(columns, WIDTHS, strict=True):
            column.setPreferredWidth(width)
