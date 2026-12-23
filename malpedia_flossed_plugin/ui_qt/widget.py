"""The panel of the IDA and Binary Ninja plugins.

The icon tinting and the look of the table are adapted from mcrit-plugin
(https://github.com/familiary/mcrit-plugin) by r0ny123.
"""

import threading
from collections.abc import Callable, Iterable
from operator import attrgetter
from typing import Protocol

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QTableView,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.config import ICONS, PRIVACY_NOTICE, FlossedConfig
from ..core.lookup import LookupFailed
from ..core.strings import (
    FamilyScore,
    Filter,
    Row,
    analyze,
    color,
    printable,
    rank_families,
    select,
)

TITLE = "Malpedia FLOSSed"
ICON_SIZE = QSize(20, 20)
MAX_RANKED = 100
MAX_SHOWN = 20_000
TINT_OPACITY = 90


class Backend(Protocol):
    def Strings(self, is_cancelled: Callable[[], bool]) -> Iterable[tuple[int, str, str]]:
        """Address, type and text. A generator is consumed on a worker thread."""

    def jump_to(self, address: int) -> None: ...


class Task(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.cancelled = threading.Event()

    def start(self, function: Callable, *arguments) -> None:
        def run():
            try:
                self.done.emit(function(*arguments))
            except LookupFailed as error:
                self.failed.emit(str(error))
            except Exception as error:
                self.failed.emit(f"{type(error).__name__}: {error}")

        threading.Thread(target=run, daemon=True).start()


def _analyze_and_rank(
    strings, config: FlossedConfig, is_cancelled: Callable[[], bool]
) -> tuple[list[Row], list[FamilyScore]]:
    rows = analyze(strings, config, is_cancelled)
    return rows, rank_families(rows)


class StringModel(QAbstractTableModel):
    # header, sort key, displayed text
    COLUMNS = (
        ("Address", attrgetter("address"), lambda row: f"{row.address:#x}"),
        ("String", lambda row: row.text.casefold(), lambda row: printable(row.text[:1000])),
        ("Families", attrgetter("family_count"), lambda row: str(row.family_count)),
        ("Score", lambda row: (row.score, len(row.text)), lambda row: f"{row.score:.2f}"),
        (
            "Tags",
            lambda row: sorted(row.match.tags) if row.match else [],
            lambda row: ", ".join(sorted(row.match.tags)) if row.match else "",
        ),
        ("Type", attrgetter("type"), attrgetter("type")),
        ("Trash score", attrgetter("trash_score"), lambda row: str(row.trash_score)),
    )
    STRING, FAMILIES, SCORE = 1, 2, 3

    def __init__(self, parent: QObject, font: QFont | None):
        super().__init__(parent)
        self.rows: list[Row] = []
        self._order = (self.SCORE, Qt.SortOrder.DescendingOrder)
        self._font = font

    def set_rows(self, rows: list[Row]) -> None:
        column, order = self._order
        self.beginResetModel()
        self.rows = rows
        if column >= 0:
            descending = order == Qt.SortOrder.DescendingOrder
            self.rows.sort(key=self.COLUMNS[column][1], reverse=descending)
        self.endResetModel()

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._order = (column, order)
        self.set_rows(self.rows)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.COLUMNS[section][0]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row, column = self.rows[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self.COLUMNS[column][2](row)
        if role == Qt.ItemDataRole.FontRole and column in (0, self.STRING):
            return self._font
        if role == Qt.ItemDataRole.BackgroundRole and column == self.FAMILIES:
            # translucent, so that it suits light and dark themes
            return QColor(*color(row), TINT_OPACITY)


class FlossedWidget(QWidget):
    def __init__(
        self,
        backend: Backend,
        config: FlossedConfig,
        open_settings: Callable[[], None],
        font: QFont | None = None,
    ):
        """font shows addresses and strings, by default the host's font for lists."""
        super().__init__()
        self._backend = backend
        self._config = config
        self._rows: list[Row] = []
        self._known = 0
        self._task: Task | None = None
        self._informed = False

        self._analyze = QAction("Analyze", self)
        self._analyze.setToolTip("Look up the strings of this binary")
        self._analyze.triggered.connect(self.analyze)
        self._cancel = QAction("Cancel", self, enabled=False)
        self._cancel.setToolTip("Stop the lookup")
        self._cancel.triggered.connect(self._cancel_lookup)
        settings = QAction("Settings", self)
        settings.setToolTip(f"{TITLE} settings")
        settings.triggered.connect(lambda: open_settings())
        self._score = QSpinBox(minimum=0, maximum=100, value=50, prefix="Min. score ")
        self._score.setToolTip("95 for strings of a single family, falling with every other family")
        self._search = QLineEdit(
            placeholderText="Filter by string, family or tag", clearButtonEnabled=True
        )
        show = QToolButton(text="Show", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        show.setToolTip("Strings that are hidden by default")
        self._menu = QMenu(self)
        show.setMenu(self._menu)
        self._invalid = self._menu.addAction("Invalid strings (cannot be looked up)")
        self._trash = self._menu.addAction("Potential trash strings")
        self._duplicates = self._menu.addAction("Duplicates")

        self._refresh_timer = QTimer(self, singleShot=True, interval=150)
        self._refresh_timer.timeout.connect(self._refresh)
        self._search.textChanged.connect(self._refresh_timer.start)
        self._score.valueChanged.connect(lambda: self._refresh_timer.start())
        for action in (self._invalid, self._trash, self._duplicates):
            action.setCheckable(True)
            action.toggled.connect(self._refresh)
        toolbar = QToolBar(iconSize=ICON_SIZE)
        toolbar.addAction(self._analyze)
        toolbar.addAction(self._cancel)
        toolbar.addWidget(show)
        toolbar.addAction(settings)
        for button in (toolbar.widgetForAction(self._analyze), show):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        filters = QHBoxLayout()
        filters.addWidget(self._search, 1)
        filters.addWidget(self._score)
        self._icons = {
            self._analyze: "satellite_dish.png",
            self._cancel: "circle_x.png",
            show: "eye.png",
            settings: "settings.png",
        }
        self._tint_icons()

        self._model = StringModel(self, font)
        self._table = QTableView(sortingEnabled=True, wordWrap=False, showGrid=False)
        self._table.setModel(self._model)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.sortByColumn(StringModel.SCORE, Qt.SortOrder.DescendingOrder)
        self._table.verticalHeader().hide()
        self._table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + 6)
        self._table.horizontalHeader().setSectionResizeMode(
            StringModel.STRING, QHeaderView.ResizeMode.Stretch
        )
        self._table.horizontalHeader().setHighlightSections(False)
        for column in (StringModel.FAMILIES, StringModel.SCORE):
            self._table.horizontalHeader().resizeSection(column, 65)
        self._table.doubleClicked.connect(lambda index: self._jump())
        self._table.selectionModel().selectionChanged.connect(self._show_details)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self._add_action("Jump to address", Qt.Key.Key_Return, self._jump)
        self._add_action("Copy string", QKeySequence.StandardKey.Copy, self._copy)

        self._details = QPlainTextEdit(
            readOnly=True, placeholderText="Select a string to see its families"
        )
        self._model.modelReset.connect(self._show_details)
        self._families = QTreeWidget(rootIsDecorated=False, uniformRowHeights=True)
        self._families.setHeaderLabels(["Family", "Score", "Strings"])
        self._families.setToolTip("Added up scores of all strings. Click a family to filter by it.")
        self._families.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._families.header().setStretchLastSection(False)
        self._families.itemClicked.connect(lambda item: self._search.setText(item.text(0)))

        for view in (self._table, self._families, self._details):
            view.installEventFilter(self)

        lower = QSplitter(Qt.Orientation.Horizontal)
        lower.addWidget(self._families)
        lower.addWidget(self._details)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._table)
        splitter.addWidget(lower)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        self._status = QLabel("Not analyzed yet", wordWrap=True)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        layout = QVBoxLayout(self)
        layout.addWidget(toolbar)
        layout.addLayout(filters)
        layout.addWidget(splitter, 1)
        layout.addWidget(self._status)

        if config.auto_analyze:
            self._informed = True
            QTimer.singleShot(0, self.analyze)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._tint_icons()

    def _tint_icons(self) -> None:
        """Draws the black icons in the text color of the host's theme."""
        for target, name in getattr(self, "_icons", {}).items():
            pixmap = QPixmap(str(ICONS / name))
            painter = QPainter(pixmap)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), self.palette().color(QPalette.ColorRole.WindowText))
            painter.end()
            target.setIcon(QIcon(pixmap))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        keys = QKeySequence.StandardKey
        if event.type() == QEvent.Type.ShortcutOverride:
            # Binary Ninja's own action for the shortcut would run instead, or neither
            if event.matches(keys.Copy) or event.matches(keys.SelectAll):
                event.accept()
                return True
        elif event.type() == QEvent.Type.KeyPress:
            if watched is self._table and event.matches(keys.Copy):
                self._copy()
                return True
        return super().eventFilter(watched, event)

    def _add_action(self, text: str, shortcut, handler: Callable[[], None]) -> None:
        action = QAction(text, self._table)
        action.setShortcut(QKeySequence(shortcut))
        action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        action.triggered.connect(lambda: handler())
        self._table.addAction(action)

    def analyze(self) -> None:
        if not self._may_send():
            return
        task = self._task = Task()
        strings = self._backend.Strings(task.cancelled.is_set)
        self._set_running(True)
        self._status.setText(f"Looking up strings at {self._config.service_url}")
        self.destroyed.connect(task.cancelled.set)
        task.done.connect(self._show_results)
        task.failed.connect(self._show_error)
        task.start(_analyze_and_rank, strings, self._config, task.cancelled.is_set)

    def _cancel_lookup(self) -> None:
        self._cancel.setEnabled(False)
        self._task.cancelled.set()

    def _set_running(self, running: bool) -> None:
        self._analyze.setEnabled(not running)
        self._cancel.setEnabled(running)

    def _may_send(self) -> bool:
        if not self._informed and self._config.uses_public_service:
            buttons = QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel
            answer = QMessageBox.information(self, TITLE, PRIVACY_NOTICE, buttons)
            self._informed = answer == QMessageBox.StandardButton.Ok
            return self._informed
        return True

    def _show_error(self, message: str) -> None:
        self._set_running(False)
        self._status.setText(message)

    def _show_results(self, results: tuple[list[Row], list[FamilyScore]]) -> None:
        self._set_running(False)
        self._rows, ranking = results
        self._known = sum(row.match is not None for row in self._rows)
        self._families.clear()
        for entry in ranking[:MAX_RANKED]:
            item = QTreeWidgetItem([entry.family, f"{entry.score:.0f}", str(entry.strings)])
            for column in (1, 2):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight)
            self._families.addTopLevelItem(item)
        for column in (1, 2):
            self._families.resizeColumnToContents(column)
        self._refresh()

    def _refresh(self) -> None:
        options = Filter(
            text=self._search.text(),
            min_score=self._score.value(),
            invalid=self._invalid.isChecked(),
            trash=self._trash.isChecked(),
            duplicates=self._duplicates.isChecked(),
        )
        self._model.set_rows(select(self._rows, options))
        self._status.setText(
            f"{len(self._model.rows)} shown, {self._known} known, {len(self._rows)} strings in total"
        )

    def _selected(self) -> Row | None:
        indexes = self._table.selectionModel().selectedRows()
        return self._model.rows[indexes[0].row()] if indexes else None

    def _jump(self) -> None:
        if row := self._selected():
            self._backend.jump_to(row.address)

    def _copy(self) -> None:
        if row := self._selected():
            QApplication.clipboard().setText(row.text)

    def _show_details(self) -> None:
        row = self._selected()
        if row is None:
            self._details.clear()
            return
        text = printable(row.text[: MAX_SHOWN + 1])
        if len(text) > MAX_SHOWN:
            # finding the line breaks of a longer text takes Qt many seconds
            text = text[:MAX_SHOWN] + " …"
        lines = [text, ""]
        if row.match:
            lines += [
                f"Tags: {', '.join(sorted(row.match.tags)) or 'none'}",
                f"Found as: {', '.join(row.match.methods)} ({', '.join(row.match.encodings)})",
                f"Families ({row.family_count}): {', '.join(sorted(row.match.families))}",
            ]
        else:
            lines.append("Not in the collection" if row.valid else "Too long or not plain ASCII")
        self._details.setPlainText("\n".join(lines))
