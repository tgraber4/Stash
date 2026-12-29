"""The file trees on the review page of Convert to regular project."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QStyle, QTreeWidget, QTreeWidgetItem

FIRST, MORE = 100, 50  # items listed when a folder is opened, and added by each "Show more"
REL, KIND = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1
COPIED, IGNORED, PARENT, SHOW_MORE = range(4)


def in_order(folders) -> dict:
    """Sort each folder's items: folders first, then files, each by name."""
    return {rel: sorted(items, key=lambda i: (not i[1], i[0].lower())) for rel, items in folders.items()}


def copied_tree(plan) -> dict:
    """Folder -> its copied items, as (relative path, is folder, kind). The project itself is ''."""
    tree = {}
    for items, is_dir in ((plan.folders, True), (plan.files, False)):
        for rel in items:
            tree.setdefault(os.path.dirname(rel), []).append((rel, is_dir, COPIED))
    return in_order(tree)


def ignored_tree(plan) -> dict:
    """The same for ignored items, along with the copied folders that lead to them."""
    tree, seen = {}, set()
    for shown in plan.ignored:
        rel = shown.rstrip("\\")
        tree.setdefault(os.path.dirname(rel), []).append((rel, shown.endswith("\\"), IGNORED))
        up = os.path.dirname(rel)
        while up and up not in seen:
            seen.add(up)
            tree.setdefault(os.path.dirname(up), []).append((up, True, PARENT))
            up = os.path.dirname(up)
    return in_order(tree)


class FileTree(QTreeWidget):
    """Lists a folder's contents only once it is opened, a limited number at a time."""

    def __init__(self, name, colors):
        super().__init__()
        self.setAccessibleName(name)
        self.setHeaderHidden(True)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.setExpandsOnDoubleClick(False)  # one click opens a folder
        self.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.colors, self.tree, self.links = colors, {}, set()
        self.itemClicked.connect(self._clicked)
        self.itemActivated.connect(self._more)  # Enter key
        self.itemExpanded.connect(self._opened)

    def show_tree(self, tree, links=()):
        self.clear()
        self.tree, self.links = tree, {link.rstrip("\\") for link in links}
        self._fill(self.invisibleRootItem(), FIRST)

    def _clicked(self, item):
        if item.data(0, KIND) == SHOW_MORE:
            self._more(item)
        else:
            item.setExpanded(not item.isExpanded())

    def _opened(self, item):
        if not item.childCount():
            self._fill(item, FIRST)

    def _more(self, item):
        if item.data(0, KIND) == SHOW_MORE:
            parent = item.parent() or self.invisibleRootItem()
            parent.removeChild(item)
            self._fill(parent, MORE)

    def _fill(self, parent, limit):
        """List the next items of a folder, after those it already shows."""
        items, start = self.tree.get(parent.data(0, REL) or "", []), parent.childCount()
        icons, policy = QStyle.StandardPixmap, QTreeWidgetItem.ChildIndicatorPolicy
        for rel, is_dir, kind in items[start:start + limit]:
            note = " (link, not followed)" if rel in self.links else ""
            item = QTreeWidgetItem([os.path.basename(rel) + note])
            item.setData(0, REL, rel)
            item.setData(0, KIND, kind)
            item.setToolTip(0, rel)
            item.setIcon(0, self.style().standardIcon(icons.SP_DirIcon if is_dir else icons.SP_FileIcon))
            item.setChildIndicatorPolicy(policy.ShowIndicator if rel in self.tree
                                         else policy.DontShowIndicator)
            if kind == IGNORED:
                item.setForeground(0, QColor(self.colors["ignored"]))
            parent.addChild(item)
            if kind == PARENT:  # start open, so ignored items can be seen
                item.setExpanded(True)
        left = len(items) - start - limit
        if left > 0:
            item = QTreeWidgetItem([f"Show {min(MORE, left)} more ({left} not shown)"])
            item.setData(0, KIND, SHOW_MORE)
            item.setForeground(0, QColor(self.colors["accent"]))
            parent.addChild(item)
