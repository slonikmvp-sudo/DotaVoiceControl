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
        self.prefix_wait = False

    def feed(self, frame, start):
        rms = audioop.rms(frame, 2)
        speech = self.vad.is_speech(frame, 16000)
        if not speech:
            self.floor = .94 * self.floor + .06 * min(rms, 900)
        voiced = speech and rms > max(45, self.floor * 1.65)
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
        self.reset()

    def reset(self):
        self.pending.clear()
        self.voiced = self.quiet = 0
        self.origin = None
        self.prefix_wait = False
