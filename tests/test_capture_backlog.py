"""Exercise the PortAudio callback and worker without a microphone or wall-clock sleeps."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from dvc.core import DEFAULTS
from dvc.speech import CAPTURE_BLOCKS, Capture


class CaptureBacklog(unittest.TestCase):
    def exercise(self, fault):
        now = [100.0]
        heard = []
        fed = []
        callback = None

        def push(marker, age=.02, overflow=False):
            clock = SimpleNamespace(currentTime=now[0], inputBufferAdcTime=now[0] - age)
            callback(bytes([marker, 0]) * 320, 320, clock, SimpleNamespace(input_overflow=overflow))

        class Stream:
            active = True

            def __init__(self, **options):
                nonlocal callback
                callback = options["callback"]

            def __enter__(self):
                push(1)
                return self

            def __exit__(self, *args):
                pass

        class Segment:
            levels = (10, 10, 5, True)

            def __init__(self, *args):
                pass

            def feed(self, data, start, sensitivity, noise):
                marker = data[0]
                fed.append(marker)
                if marker == 1:
                    if fault == "driver":
                        push(2, overflow=True)
                    elif fault == "queue":
                        for _ in range(CAPTURE_BLOCKS + 1):
                            push(2)
                    elif fault == "old_adc":
                        push(2, age=1.5)
                        return None
                    elif fault == "slow_decoder":
                        now[0] += .5
                        push(3)
                return {"text": "щит", "origin": start, "result": [{"conf": 1, "end": .02}]}

        device = dict(name="test", hostapi=0, max_input_channels=1)
        sd = SimpleNamespace(
            _terminate=lambda: None, _initialize=lambda: None, RawInputStream=Stream,
            query_devices=lambda *args: device if args else [device],
            query_hostapis=lambda: [{"name": "host"}], check_input_settings=lambda **kw: None,
            PortAudioError=OSError,
        )
        capture = object.__new__(Capture)
        capture.serial, capture.done, capture.controls = 1, False, (65, True)
        capture.status = capture.level = lambda *_: None
        capture.diagnostics = None

        def on_result(*args):
            heard.append(fed[-1])
            if fed[-1] == 3:
                capture.done = True

        capture.result = on_result
        model = Mock()
        model.restart.side_effect = lambda: push(3)
        with patch.dict(sys.modules, sounddevice=sd), patch("dvc.endpoint.SpeechSegmenter", Segment), \
                patch("dvc.speech.time", SimpleNamespace(monotonic=lambda: now[0])):
            capture.stream(1, model, DEFAULTS)
        self.assertEqual(fed, [1, 3])
        self.assertEqual(heard, [3])
        self.assertEqual(model.restart.call_count, int(fault != "slow_decoder"))

    def test_driver_overflow_discards_in_flight_result(self):
        self.exercise("driver")

    def test_full_queue_discards_backlog_and_resumes(self):
        self.exercise("queue")

    def test_old_adc_timestamp_survives_callback_clock_conversion(self):
        self.exercise("old_adc")

    def test_slow_decode_cannot_emit_late_result(self):
        self.exercise("slow_decoder")
