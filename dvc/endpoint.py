"""Speech-gated decoding, one confidence-scored final per speech segment."""
import audioop
from collections import deque
import webrtcvad

# VAD aggressiveness, voiced evidence and quiet tail in 20 ms frames.
MODES = {"fast": (1,3,4), "balanced": (2,4,7), "precise": (3,6,14)}

class SpeechSegmenter:
    def __init__(self, model, mode):
        aggression,self.minimum,self.tail = MODES[mode]
        self.vad = webrtcvad.Vad(aggression)
        self.model = model
        self.history = deque(maxlen=6)
        self.voiced = self.quiet = 0
        self.origin = None
        self.floor = 50.
        self.mode = mode
        self.overlong=False

    def feed(self, frame, start):
        rms = audioop.rms(frame,2)
        speech = self.vad.is_speech(frame,16000)
        if not speech:
            self.floor = .94*self.floor + .06*min(rms,900)
        voiced = speech and rms > max(45,self.floor*1.65)
        if self.origin is None:
            self.history.append((frame,start))
            if not voiced:
                return
            self.origin = self.history[0][1]
            for block,_ in self.history:
                self.model.advance(block)
            self.history.clear()
        else:
            self.model.advance(frame)
        self.voiced += int(voiced)
        self.quiet = 0 if voiced else self.quiet+1
        if self.quiet < self.tail and start-self.origin < 8:
            return
        # A short gap inside a configured multiword utterance may be a word boundary.
        if self.quiet == self.tail:
            partial = self.model.partial()
            self.prefix_wait = bool(partial and any(p.startswith(partial+" ") for p in self.model.aliases))
        if getattr(self,"prefix_wait",False) and self.quiet < self.tail+8 and start-self.origin < 8:
            return
        if start-self.origin >= 8:
            self.overlong=True
        data = self.model.finish()
        data["origin"] = self.origin
        valid = self.voiced >= self.minimum and not self.overlong
        if self.quiet>=self.tail:
            self.overlong=False
        self.voiced = self.quiet = 0
        self.origin = None
        return data if valid else None
