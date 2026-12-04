import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtWidgets as W
    from dvc.widgets import init_style, HeroPicker
    from dvc.core import ROOT, Library, Store
    from dvc.window import Window
except ImportError:
    W = None


@unittest.skipUnless(W, "нужен PySide6")
class DesktopFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])
        init_style(cls.app)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.win = Window(Store(Library(ROOT / "assets/catalog"), Path(temp.name) / "settings.json"))
        self.addCleanup(self.win.shutdown)
        self.win.show()
        self.app.processEvents()

    def test_edit_switch_export_and_test_without_input(self):
        win = self.win
        field = next(f for f in win.findChildren(W.QLineEdit) if f.accessibleName().endswith("Meat Hook"))
        field.setText(" за   мной,   ХУК , hook ")
        field.editingFinished.emit()
        self.assertEqual(field.text(), "за мной, хук, hook")
        self.assertEqual(win.index["за мной"].key, "Q")
        previous = win.serial
        win.choose("axe")
        self.assertNotIn("за мной", win.index)
        win.recognized(previous, "хук", 1, time.monotonic())
        self.assertIsNone(win.last)
        win.choose("pudge")
        for page in range(7):
            win.navigate(page)
            self.app.processEvents()
        win.navigate(5)
        win.active = True
        with patch.object(win.dispatch, "send", side_effect=AssertionError("test input")):
            win.recognized(win.serial, "за мной", 0.9, time.monotonic() - 0.2)
        self.assertTrue(win.last.ok and win.last.test)
        self.assertEqual(win.views["key"].text(), "Q")
        win.panic()
        win.toggle(global_key=True)
        self.assertFalse(win.active)

    def test_hero_search(self):
        picker = HeroPicker(self.win.store.lib, "pudge", self.win)
        picker.findChild(W.QLineEdit).setText("kez")
        listing = picker.findChild(W.QListWidget)
        shown = [listing.item(i) for i in range(listing.count()) if not listing.item(i).isHidden()]
        self.assertEqual([i.text() for i in shown], ["Kez"])
        picker.findChild(W.QLineEdit).returnPressed.emit()
        self.assertEqual(picker.selected, "kez")
