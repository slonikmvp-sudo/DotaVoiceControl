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

    def test_live_sliders_and_switches(self):
        win = self.win
        win.navigate(4)
        generation = win.serial
        sliders = {s.accessibleName(): s for s in win.findChildren(W.QSlider) if not s.isHidden()}
        for key, title in (("sensitivity", "Чувствительность"), ("confidence", "Порог уверенности")):
            for value in (0, 50, 100):
                sliders[title].setValue(value)
                self.assertEqual(win.routing[4][key], value)
                self.assertEqual(Store(win.store.lib, win.store.path).state["settings"][key], value)
                self.assertEqual(win.serial, generation)
                if key == "sensitivity":
                    self.assertEqual(win.capture.controls[0], value)
        for key, title in (("noise", "Подавление шума"), ("repeat", "Защита от повторов")):
            control = next(c for c in win.findChildren(W.QCheckBox) if not c.isHidden() and c.accessibleName() == title)
            for value in (False, True):
                control.setChecked(value)
                self.assertEqual(win.routing[4][key], value)
                self.assertEqual(win.serial, generation)
                if key == "noise":
                    self.assertEqual(win.capture.controls[1], value)

    def test_recognizer_selection_routing_and_autostart(self):
        win = self.win
        with patch("dvc.window.list_devices", return_value=["Test input"]):
            win.navigate(4)
        combos = {c.accessibleName(): c for c in win.findChildren(W.QComboBox)}
        for key, label, values in [
            ("language", "Язык словаря", ["en", "ru"]),
            ("mode", "Режим распознавания", ["fast", "precise", "balanced"]),
            ("microphone", "Микрофон", ["Test input", ""]),
        ]:
            for value in values:
                combos[label].setCurrentIndex(combos[label].findData(value))
                self.assertEqual(win.capture.request[0][key], value)
                self.assertEqual(Store(win.store.lib, win.store.path).state["settings"][key], value)
        spin = win.findChild(W.QSpinBox)
        for interval in (100, 2550, 5000):
            spin.setValue(interval)
            self.assertEqual(win.routing[4]["cooldown"], interval)
        box = next(c for c in win.findChildren(W.QCheckBox) if "Windows" in c.accessibleName())
        with patch("dvc.window.win.set_autostart") as registry:
            for enabled in (True, False):
                box.setChecked(enabled)
                registry.assert_called_with(enabled)
                self.assertEqual(Store(win.store.lib, win.store.path).state["settings"]["autostart"], enabled)

    def test_autostart_save_failure_restores_registry(self):
        with patch("dvc.window.win.set_autostart") as registry, patch.object(
            self.win.store, "commit", side_effect=OSError("disk full")
        ), patch.object(self.win, "error"):
            self.assertFalse(self.win.set_option("autostart", True))
            self.assertEqual([call.args for call in registry.call_args_list], [(True,), (False,)])
