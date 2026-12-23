import time

from docking.widgets.table import TableSortState
from java.lang import Double, Integer, String
from javax.swing import SwingUtilities
from jpype import JImplements, JOverride

from ..core.strings import Row, printable


@JImplements("ghidra.app.tablechooser.AddressableRowObject")
class TableRow:
    def __init__(self, address, row: Row, position: int):
        self._address = address
        self.position = position
        self.row = row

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

    @JOverride
    def getColumnName(self):
        return self._name

    @JOverride
    def getColumnClass(self):
        return self._kind.class_

    @JOverride
    def getColumnValue(self, item):
        return self._kind(self._value(item.row))

    @JOverride
    def compare(self, first, second):
        a, b = self._value(first.row), self._value(second.row)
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
SCORE = 2
WIDTHS = (100, 335, 80, 85, 90, 220, 85)


def show(dialog, rows: list[Row], addresses: dict) -> None:
    for column in COLUMNS:
        dialog.addCustomColumn(Column(*column))
    table = dialog.getTable()
    # Ghidra's own columns, most of them hidden, come first
    score = table.getModel().getColumnCount() - len(COLUMNS) + SCORE
    dialog.setPreferredSize(sum(WIDTHS), 500)
    # Ghidra calls back into Python for every comparison. Rows that arrive in order need one each,
    # and none while they are being added to an unsorted table.
    dialog.setSortState(TableSortState.createUnsortedSortState())
    ordered = sorted(rows, key=lambda row: (row.score, len(row.text)), reverse=True)
    for position, row in enumerate(ordered):
        dialog.add(TableRow(addresses[row.address], row, position))
    dialog.setSortState(TableSortState.createDefaultSortState(score, False))
    dialog.show()
    # Ghidra restores the columns 250 ms after opening: evenly, until the user has resized one
    time.sleep(0.5)
    SwingUtilities.invokeLater(lambda: _set_widths(table.getColumnModel()))


def _set_widths(model) -> None:
    columns = [model.getColumn(index) for index in range(model.getColumnCount())]
    current = [column.getPreferredWidth() for column in columns[1:]]
    if len(columns) == len(WIDTHS) and max(current) - min(current) < 50:
        for column, width in zip(columns, WIDTHS, strict=True):
            column.setPreferredWidth(width)
