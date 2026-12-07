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

    def test_mouse_drag_previews_percent_and_saves_once(self):
        from PySide6 import QtCore as C, QtTest
        win = self.win
        win.navigate(4)
        self.app.processEvents()
        for title, key in [("Чувствительность", "sensitivity"), ("Порог уверенности", "confidence")]:
            slider = next(s for s in win.findChildren(W.QSlider) if s.isVisible() and s.accessibleName() == title)
            option = W.QStyleOptionSlider()
            slider.initStyleOption(option)
            handle = slider.style().subControlRect(W.QStyle.CC_Slider, option, W.QStyle.SC_SliderHandle, slider)
            initial = win.settings[key]
            preview = next(l for l in slider.parentWidget().findChildren(W.QLabel) if l.text() == f"{initial}%")
            with patch.object(win.store, "commit", wraps=win.store.commit) as commit:
                QtTest.QTest.mousePress(slider, C.Qt.LeftButton, pos=handle.center())
                for x in [slider.width() // 2, slider.width() // 4]:
                    pos = C.QPoint(x, handle.center().y())
                    QtTest.QTest.mouseMove(slider, pos)
                    self.assertNotEqual(initial, slider.sliderPosition())
                    self.assertEqual(preview.text(), f"{slider.sliderPosition()}%")
                    self.assertEqual(win.settings[key], initial)
                    commit.assert_not_called()
                QtTest.QTest.mouseRelease(slider, C.Qt.LeftButton, pos=pos)
                commit.assert_called_once()
                self.assertEqual(Store(win.store.lib, win.store.path).state["settings"][key], slider.value())

    def test_test_timing_does_not_show_previous_game_input(self):
        win = self.win
        win.last_sent = win.dispatch.evaluate("хук", 1, time.monotonic(), win.index,
                                               win.settings, enabled=True, test=True)
        win.last_sent.input_ms = 18.75
        win.navigate(5)
        win.recognized(win.serial, "хук", 1, time.monotonic())
        self.assertTrue(win.last.test)
        self.assertIn("не отправлялся", win.views["timing"].text())
        self.assertNotIn("18.75", win.views["timing"].text())
