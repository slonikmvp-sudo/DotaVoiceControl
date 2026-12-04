import unittest
from unittest.mock import Mock
from dvc.endpoint import SpeechSegmenter


class SpeechGateTests(unittest.TestCase):
    def setUp(self):
        self.model = Mock(aliases={})
        self.model.partial.return_value = ""
        self.model.finish.side_effect = lambda: {"text": "щит"}
        self.segment = SpeechSegmenter(self.model, "balanced")
        self.silence = bytes(640)
        self.voice = b"\x00\x20" * 320
        self.segment.vad = Mock()
        self.segment.vad.is_speech.side_effect = lambda frame, rate: frame == self.voice
        self.frames = 0

    def feed(self, blocks):
        events = []
        for frame in blocks:
            result = self.segment.feed(frame, self.frames / 50)
            self.frames += 1
            if result:
                events.append(result)
        return events

    def test_subthreshold_impulses_do_not_start_decoder(self):
        self.feed(([self.voice] * 3 + [self.silence] * 7) * 100)
        self.model.advance.assert_not_called()
        self.model.finish.assert_not_called()

    def test_admission_preserves_preroll_and_internal_pause(self):
        blocks = [self.silence] * 2 + [self.voice] * 3 + [self.silence, self.voice]
        self.feed(blocks)
        self.model.advance.assert_called_once_with(b"".join(blocks))
        self.assertEqual(self.feed([self.silence] * 8), [{"text": "щит", "origin": 0}])

    def test_long_noise_cannot_trigger_until_next_utterance(self):
        self.assertFalse(self.feed([self.voice] * 900 + [self.silence] * 10))
        self.model.restart.assert_called_once()
        self.assertEqual(len(self.feed(([self.voice] * 5 + [self.silence] * 8) * 2)), 2)
