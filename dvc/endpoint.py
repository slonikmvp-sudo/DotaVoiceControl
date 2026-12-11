"""Speech-gated decoding, one confidence-scored final per speech segment."""
import audioop
from collections import deque
import webrtcvad

# VAD aggressiveness, voiced evidence and quiet tail in 20 ms frames.
MODES = {"fast": (1, 3, 4), "balanced": (2, 4, 7), "precise": (3, 6, 14)}


class SpeechSegmenter:
    def __init__(self, model, mode):
        aggression, self.minimum, self.tail = MODES[mode]
        self.vad = webrtcvad.Vad(aggression)
        self.model = model
        self.history = deque(maxlen=6)
        self.pending = bytearray()
        self.voiced = self.quiet = 0
        self.origin = None
        self.floor = 50.0
        self.overlong = False
        self.short_segments = 0
        self.long_segments = 0
        self.prefix_wait = False

    def feed(self, frame, start, sensitivity=65, noise=True):
        rms = audioop.rms(frame, 2)
        speech = self.vad.is_speech(frame, 16000)
        self.vad_speech = speech
        if not speech:
            self.floor = .94 * self.floor + .06 * min(rms, 900)
        # Map the slider to a microphone admission level, in dBFS, without gain.
        threshold = 32768 * 10 ** ((-30 - sensitivity * .32) / 20)
        if noise:
            threshold = max(threshold, min(650, self.floor * 1.65))
        if self.origin is not None:
            threshold *= .70  # Hysteresis keeps quieter syllables in the current command.
        voiced = speech and rms > threshold
        processed = rms
        if noise and not speech and (self.origin is None or self.quiet >= 2):
            frame = audioop.mul(frame, 2, .25)
            processed = audioop.rms(frame, 2)
        self.levels = (rms, processed, threshold, voiced)
        self.quiet = 0 if voiced else self.quiet + 1

        if self.overlong:
            if self.quiet >= self.tail:
                self.overlong = False
            return

        if self.origin is None:
            self.history.append((frame, start))
            if not voiced:
                return
            self.origin = self.history[0][1]
            self.pending.extend(b"".join(block for block, _ in self.history))
            self.history.clear()
        elif self.voiced < self.minimum:
            self.pending.extend(frame)
        else:
            self.model.advance(frame)

        self.voiced += int(voiced)
        if self.pending and self.voiced >= self.minimum:
            self.model.advance(bytes(self.pending))
            self.pending.clear()

        if start - self.origin >= 8:
            self.long_segments += 1
            self.overlong = self.quiet < self.tail
            if self.voiced >= self.minimum:
                self.model.restart()
        elif self.quiet < self.tail:
            return
        elif self.voiced >= self.minimum:
            if self.quiet == self.tail:
                partial = self.model.partial()
                self.prefix_wait = bool(partial and any(
                    p.startswith(partial + " ") for p in self.model.aliases
                ))
            if self.prefix_wait and self.quiet < self.tail + 8:
                return
            data = self.model.finish()
            data["origin"] = self.origin
            self.reset()
            return data
        else:
            self.short_segments += 1
        self.reset()

    def reset(self):
        self.pending.clear()
        self.voiced = self.quiet = 0
        self.origin = None
        self.prefix_wait = False
