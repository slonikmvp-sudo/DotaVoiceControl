import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from dvc.core import ROOT, DEFAULTS, Library, default_state, index_actions
from dvc.speech import Capture, MODELS, NativeVosk, report

FIXTURES = Path(__file__).parent / "fixtures"
MODELDIR = Path(os.environ.get("DVC_MODELS", ROOT / "models"))


def pcm(name):
    with wave.open(str(FIXTURES / (name + ".wav")), "rb") as w:
        return w.readframes(w.getnframes())


@unittest.skipUnless(
    all((MODELDIR / name / "am/final.mdl").exists() for name in MODELS.values()),
    "нужны обе распакованные модели",
)
class OfflineSpeech(unittest.TestCase):
    def test_real_vosk_both_languages(self):
        index = index_actions(Library(ROOT / "assets/catalog").actions(default_state()))
        for language, fixture, phrase in [
            ("ru", "ru", "защита"),
            ("ru", "ulta", "ульта"),
            ("en", "en", "one zero zero zero one"),
        ]:
            with self.subTest(language=language, fixture=fixture):
                model = NativeVosk(language)
                try:
                    self.assertEqual(model.grammar([*index, phrase]), [])
                    data = pcm(fixture)
                    found = []
                    for i in range(0, len(data), 1280):
                        report(model.accept(data[i : i + 1280]), 25.0, lambda *r: found.append(r))
                    self.assertEqual(len(found), 1)
                    text, confidence, end = found[0]
                    self.assertEqual(text, phrase)
                    self.assertGreaterEqual(confidence, 0.80)
                    self.assertGreater(end, 25.0)
                finally:
                    model.close()

    def test_model_rejects_ambiguous_pronunciations(self):
        model = NativeVosk("ru")
        try:
            self.assertEqual(set(model.grammar(["зацепи", "за цепи", "щит"])), {"зацепи", "за цепи"})
            self.assertEqual(model.aliases, {"щит": "щит"})
        finally:
            model.close()

    def test_reconnect_and_bounded_capture_with_real_decoder(self):
        """Simulate a disconnected device then feed timed PCM through the production callback."""
        samples = pcm("ru")
        complete, failed = threading.Event(), threading.Event()
        heard = []

        class Stream:
            active = True

            def __init__(self, **options):
                self.callback = options["callback"]
                self.stop = threading.Event()

            def __enter__(self):
                def feed():
                    origin = time.monotonic()
                    for i in range(0, len(samples), 1280):
                        if self.stop.wait(0.04):
                            break
                        self.callback(
                            samples[i : i + 1280],
                            640,
                            SimpleNamespace(
                                currentTime=origin + i / 32000 + 0.04, inputBufferAdcTime=origin + i / 32000
                            ),
                            SimpleNamespace(input_overflow=False),
                        )

                self.thread = threading.Thread(target=feed, daemon=True)
                self.thread.start()
                return self

            def __exit__(self, *args):
                self.stop.set()
                self.thread.join()

        calls = []

        def devices(device=None, kind=None):
            if kind:
                return {"default_samplerate": 16000}
            calls.append(True)
            return [] if len(calls) == 1 else [dict(name="Тест", hostapi=0, max_input_channels=1)]

        sd = SimpleNamespace(
            _terminate=lambda: None,
            _initialize=lambda: None,
            query_hostapis=lambda: [dict(name="Host")],
            query_devices=devices,
            check_input_settings=lambda **kw: None,
            RawInputStream=Stream,
            PortAudioError=OSError,
        )

        def on_result(*args):
            heard.append(args)
            complete.set()

        with patch.dict(sys.modules, sounddevice=sd):
            capture = Capture(
                lambda _, text: failed.set() if "отключено" in text else None,
                lambda *_: None,
                on_result,
                lambda *_: None,
            )
            try:
                generation = capture.configure({**DEFAULTS, "microphone": "Host · Тест"}, ["защита", "щит"])
                self.assertTrue(failed.wait(8), "ожидалось отключение")
                self.assertTrue(complete.wait(12), "ожидалось повторное подключение")
                self.assertEqual(heard[0][0:2], (generation, "защита"))
                self.assertGreaterEqual(heard[0][2], 0.8)
                self.assertGreater(time.monotonic(), heard[0][3])
            finally:
                capture.close()
            self.assertFalse(capture.thread.is_alive())
