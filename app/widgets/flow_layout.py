"""Responsive FlowLayout for PySide6 toolbars & button rows (prevents horizontal clipping & overlap)."""
from typing import List
from PySide6.QtCore import Qt, QPoint, QRect, QSize
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QWidget


class FlowLayout(QLayout):
    """A standard Qt responsive wrapping layout that flows items onto new lines when width is narrow."""

    def __init__(self, parent: QWidget = None, margin: int = 0, h_spacing: int = 8, v_spacing: int = 6):
        super().__init__(parent)
        self._items: List[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self):
        while self._items:
            item = self.takeAt(0)
            del item

    def addItem(self, item: QLayoutItem):
        self._items.append(item)

    def horizontalSpacing(self) -> int:
        return self._h_spacing

    def verticalSpacing(self) -> int:
        return self._v_spacing

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            w = item.widget()
            if w is not None and not w.isVisibleTo(self.parentWidget()):
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        row_items: List[tuple] = []

        def flush_row(items_in_row, row_y, row_h):
            if test_only or not items_in_row:
                return
            for item_obj, ix, iw, ih in items_in_row:
                # Vertically center each widget within the row height
                iy = row_y + max(0, (row_h - ih) // 2)
                item_obj.setGeometry(QRect(QPoint(ix, iy), QSize(iw, ih)))

        for item in self._items:
            w = item.widget()
            if w is not None and not w.isVisibleTo(self.parentWidget()):
                continue

            hint = item.sizeHint()
            iw = hint.width()
            ih = hint.height()

            # Clamp single item width to available width if wider than container
            if eff.width() > 0 and iw > eff.width():
                iw = eff.width()

            next_x = x + iw + self._h_spacing
            if next_x - self._h_spacing > eff.right() + 1 and line_height > 0:
                flush_row(row_items, y, line_height)
                row_items = []
                x = eff.x()
                y = y + line_height + self._v_spacing
                next_x = x + iw + self._h_spacing
                line_height = 0

            row_items.append((item, x, iw, ih))
            x = next_x
            line_height = max(line_height, ih)

        flush_row(row_items, y, line_height)
        return y + line_height - rect.y() + m.bottom()
