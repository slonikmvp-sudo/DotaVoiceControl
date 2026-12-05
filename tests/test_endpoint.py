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

    def test_sensitivity_controls_admission_and_noise_changes_pcm(self):
        for sensitivity, admitted in [(0, False), (50, True), (100, True)]:
            segment = SpeechSegmenter(self.model, "balanced")
            segment.vad = Mock()
            segment.vad.is_speech.return_value = True
            frame = (250).to_bytes(2, "little") * 320
            segment.feed(frame, 0, sensitivity, False)
            self.assertEqual(segment.levels[3], admitted)
        for noise, expected in [(False, 200), (True, 50)]:
            segment = SpeechSegmenter(self.model, "balanced")
            segment.vad = Mock()
            segment.vad.is_speech.return_value = False
            segment.feed((200).to_bytes(2, "little") * 320, 0, 65, noise)
            self.assertEqual(segment.levels[:2], (200, expected))
            self.assertEqual(int.from_bytes(segment.history[0][0][:2], "little"), expected)
