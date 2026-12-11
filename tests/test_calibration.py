import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6 import QtWidgets as W
    from dvc.calibration import CalibrationDialog, confidence_for, sensitivity_for
except ImportError:
    W = None


@unittest.skipUnless(W, "нужен PySide6")
class MicrophoneCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = W.QApplication.instance() or W.QApplication([])

    def setUp(self):
        self.now = 10.
        clock = patch("dvc.calibration.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.settings = {"confidence": 80, "sensitivity": 65}
        self.dialog = CalibrationDialog(None, ["Хук", "щит", "ульта"], self.settings)
        self.dialog.show()
        self.addCleanup(self.dialog.close)

    def frames(self, count, raw, voiced=False, interval=.1):
        for _ in range(count):
            self.now += interval
            self.dialog.observe(raw, 22, voiced)

    def measure(self, raw, voiced=False):
        self.dialog.next.click()
        self.frames(31, raw, voiced)

    def finish_levels(self):
        self.frames(4, 140)
        self.dialog.next.click()
        self.measure(22)
        self.measure(490, True)
        self.measure(120, True)

    def test_thresholds_follow_room_voice_and_recognizer_scores(self):
        self.assertGreater(sensitivity_for(20, 750, 150), sensitivity_for(20, 750, 300))
        self.assertLess(sensitivity_for(70, 750, 150), sensitivity_for(20, 750, 150))
        self.assertEqual(sensitivity_for(1, 3, 2), 100)
        self.assertEqual(sensitivity_for(2000, 8000, 4000), 0)
        self.assertEqual(confidence_for([.94, .89, .99]), 84)

    def test_matches_expected_finals_before_offering_confirmation(self):
        d = self.dialog
        preview = []
        d.sensitivity_preview.connect(preview.append)
        self.finish_levels()
        self.assertEqual(d.stage, "phrases")
        self.assertEqual(preview, [sensitivity_for(22, 490, 120)])
        self.frames(20, 2000, True)
        d.heard("щит", 1)
        d.heard("хук", float("nan"))
        d.heard("хук", .2)
        d.heard("хук", 0)
        self.assertEqual(d.scores, [])
        self.assertEqual(d.recommendations, {})
        d.heard("  ХУК ", .88)
        d.heard("щит", .93)
        d.heard("ульта", .89)
        self.assertEqual(d.stage, "review")
        self.assertEqual(d.recommendations, {"sensitivity": preview[0], "confidence": 83})
        self.assertTrue(d.isVisible())
        self.assertEqual(self.settings, {"confidence": 80, "sensitivity": 65})
        d.next.click()
        self.assertEqual(d.result(), W.QDialog.Accepted)

    def test_rejects_incomplete_signal_or_contaminated_samples(self):
        d = self.dialog
        self.frames(5, 0)
        self.assertFalse(d.next.isEnabled())
        self.frames(5, 100)
        d.next.click()
        d.next.click()
        self.frames(4, 20, interval=.8)
        self.assertEqual(d.stage, "silence")
        self.assertIn("Недостаточно", d.feedback.text())
        self.measure(300, True)
        self.assertEqual(d.stage, "silence")
        self.measure(90)
        self.measure(95)
        self.assertEqual(d.stage, "normal")
        self.assertIn("шума", d.feedback.text())
        d.next.click()
        self.frames(7, 800, True)
        self.now += 2
        d.check_stream()
        self.assertEqual(d.stage, "input")
        self.assertEqual(d.levels, {})
        self.assertFalse(d.next.isEnabled())
        self.frames(4, 20)
        self.assertTrue(d.next.isEnabled())

    def test_missing_vocabulary_manual_and_cancel(self):
        d = self.dialog
        d.set_phrases([])
        self.finish_levels()
        d.heard("хук", 1)
        self.assertEqual(d.stage, "phrases")
        self.assertFalse(d.next.isEnabled())
        self.assertEqual(d.recommendations, {})
        d.set_phrases(["щит"])
        for _ in range(3):
            d.heard("щит", .97)
        self.assertEqual(d.stage, "review")
        d.reject()
        self.assertEqual(d.result(), W.QDialog.Rejected)
        self.assertFalse(d.manual_requested)
        d.show()
        d.manual()
        self.assertTrue(d.manual_requested)
        self.assertEqual(d.result(), W.QDialog.Rejected)
        self.assertEqual(self.settings, {"confidence": 80, "sensitivity": 65})


@unittest.skipUnless(W, "нужен PySide6")
class CalibrationRouting(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from dvc.core import ROOT, Library, Store
        from dvc.window import Window

        self.app = W.QApplication.instance() or W.QApplication([])
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Library(ROOT / "assets/catalog"), Path(temp.name) / "settings.json")
        self.store.commit(lambda state: state["settings"].update(listen=False))
        capture = patch("dvc.window.Capture", autospec=True)
        self.worker = capture.start().return_value
        self.addCleanup(capture.stop)
        self.worker.configure.side_effect = iter(range(1, 30))
        self.worker.controls = (65, True)
        self.win = Window(self.store)
        self.addCleanup(self.win.shutdown)
        self.win.navigate(4)

    def exercise_dialog(self, dialog):
        import time
        win = self.win
        self.assertTrue(win.routing[1])
        self.assertTrue(win.routing[2])
        self.assertTrue(dialog.prompts)
        dialog.levels = {"silence": 20, "normal": 600, "quiet": 140}
        dialog.stage = "phrases"
        dialog.sensitivity_preview.emit(dialog.measured_sensitivity())
        generation = win.serial
        win.recognized(generation - 1, dialog.prompts[0], 1, time.monotonic())
        win.recognized(generation, dialog.prompts[0], 1, time.monotonic() - 10)
        self.assertEqual(dialog.scores, [])
        for phrase in dialog.prompts:
            win.recognized(generation, phrase, .76, time.monotonic())
        self.assertEqual(dialog.stage, "review")
        return generation

    def test_apply_then_restore_after_reloading_settings(self):
        from dvc.core import Store
        from unittest.mock import Mock
        old = self.win.settings.copy()
        self.win.dispatch.send = Mock()
        self.win.dispatch.foreground = lambda: True
        # Exercise the game-enabled entry path as well as the paused path below.
        self.win.toggle()
        def accept(dialog):
            self.exercise_dialog(dialog)
            self.assertEqual(self.win.settings["confidence"], old["confidence"])
            return W.QDialog.Accepted
        with patch.object(CalibrationDialog, "exec", accept):
            self.win.start_calibration()
        self.win.dispatch.send.assert_not_called()
        self.assertFalse(self.win.routing[2])
        self.assertTrue(self.win.routing[1])
        self.win.store = Store(self.store.lib, self.store.path)
        self.assertEqual(self.win.settings["confidence"], 71)
        self.assertEqual(self.win.settings["sensitivity"], sensitivity_for(20, 600, 140))
        self.win.undo_calibration()
        saved = Store(self.store.lib, self.store.path).state
        self.assertNotIn("before_calibration", saved)
        for key in ("confidence", "sensitivity"):
            self.assertEqual(saved["settings"][key], old[key])

    def test_cancel_and_emergency_stop_preserve_settings_and_block_late_results(self):
        import time
        from unittest.mock import Mock
        win = self.win
        win.dispatch.send = Mock()
        win.dispatch.foreground = lambda: True
        saved = self.store.path.read_bytes()
        generations = []
        def cancel(dialog):
            generations.append(self.exercise_dialog(dialog))
            win.toggle(global_key=True)
            return W.QDialog.Rejected
        with patch.object(CalibrationDialog, "exec", cancel):
            win.start_calibration()
        self.assertEqual(saved, self.store.path.read_bytes())
        self.assertFalse(win.routing[1])
        self.assertEqual(self.worker.controls[0], win.settings["sensitivity"])
        win.recognized(generations[0], "щит", 1, time.monotonic())
        def stop(dialog):
            self.exercise_dialog(dialog)
            win.panic()
            return W.QDialog.Accepted
        with patch.object(CalibrationDialog, "exec", stop):
            win.start_calibration()
        self.assertTrue(win.emergency)
        self.assertFalse(win.routing[1])
        self.assertNotIn("before_calibration", self.store.state)
        win.dispatch.send.assert_not_called()

    def test_live_quiet_speech_reaches_wizard_below_current_admission_threshold(self):
        import struct
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock
        from dvc.speech import Capture

        win = self.win
        device = dict(name="Тест", hostapi=0, max_input_channels=1)
        class Stream:
            active = True
            def __init__(self, **options):
                self.callback = options["callback"]
            def __enter__(self):
                self.callback(struct.pack("<320h", *([20] * 320)), 320,
                              SimpleNamespace(currentTime=1.02, inputBufferAdcTime=1),
                              SimpleNamespace(input_overflow=False))
                return self
            def __exit__(self, *exc):
                pass
        sd = SimpleNamespace(
            _terminate=lambda: None, _initialize=lambda: None, RawInputStream=Stream,
            query_devices=lambda *args: device if args else [device],
            query_hostapis=lambda: [{"name": "host"}], check_input_settings=lambda **kw: None,
            PortAudioError=OSError,
        )
        def trial(dialog):
            capture = object.__new__(Capture)
            capture.serial, capture.done, capture.controls = win.serial, False, (0, False)
            capture.level = capture.status = lambda *_: None
            def observe(serial, snapshot):
                win.show_diagnostics(serial, snapshot)
                capture.done = True
            capture.diagnostics = observe
            with patch.dict(sys.modules, sounddevice=sd), patch("webrtcvad.Vad.is_speech", return_value=True):
                capture.stream(win.serial, Mock(language="ru"), win.settings)
            self.assertEqual(dialog.input_frames, 1)
            self.assertIn("VAD): да", dialog.meter.text())
            return W.QDialog.Rejected
        with patch.object(CalibrationDialog, "exec", trial):
            win.start_calibration()
