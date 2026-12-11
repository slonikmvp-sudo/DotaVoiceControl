"""Streaming mono PCM, local constrained Vosk grammar, bounded work queue."""

from __future__ import annotations
import audioop
import ctypes as C
import importlib.util
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import queue
import re
import sys
import threading
import time
from .core import ROOT, normalize

MODELS = {"ru": "vosk-model-small-ru-0.22", "en": "vosk-model-small-en-us-0.15"}


class NativeVosk:
    def __init__(self, language):
        base = ROOT / "runtime/native"
        if sys.platform == "win32" and (base / "libvosk.dll").is_file():
            self.search = os.add_dll_directory(str(base))
            library = base / "libvosk.dll"
        else:
            spec = importlib.util.find_spec("vosk")
            if not spec:
                raise RuntimeError("Библиотека Vosk не установлена")
            base = Path(spec.origin).parent
            library = base / ("libvosk.dll" if sys.platform == "win32" else "libvosk.so")
            if sys.platform == "win32":
                self.search = os.add_dll_directory(str(base))
        self.lib = C.CDLL(str(library))
        ptr, txt, integer = C.c_void_p, C.c_char_p, C.c_int
        for name, ret, args in [
            ("vosk_set_log_level", None, [integer]),
            ("vosk_model_new", ptr, [txt]),
            ("vosk_model_free", None, [ptr]),
            ("vosk_model_find_word", integer, [ptr, txt]),
            ("vosk_recognizer_new_grm", ptr, [ptr, C.c_float, txt]),
            ("vosk_recognizer_free", None, [ptr]),
            ("vosk_recognizer_set_words", None, [ptr, integer]),
            ("vosk_recognizer_accept_waveform", integer, [ptr, txt, integer]),
            ("vosk_recognizer_partial_result", txt, [ptr]),
            ("vosk_recognizer_result", txt, [ptr]),
            ("vosk_recognizer_final_result", txt, [ptr]),
        ]:
            fn = getattr(self.lib, name)
            fn.restype, fn.argtypes = ret, args
        self.lib.vosk_set_log_level(-1)
        folder = Path(os.environ.get("DVC_MODELS", ROOT / "models")) / MODELS[language]
        # A relative ASCII path works with the Windows Kaldi file reader under Unicode user accounts.
        try:
            folder = folder.relative_to(Path.cwd())
        except ValueError:
            pass
        self.model = self.lib.vosk_model_new(str(folder).encode("utf8"))
        if not self.model:
            raise RuntimeError("Не удалось открыть модель " + MODELS[language])
        self.rec = None
        self.language = language

    def grammar(self, phrases):
        self.drop_recognizer()
        candidates = {}
        missing = []

        @lru_cache(maxsize=8192)
        def known(word):
            return self.lib.vosk_model_find_word(self.model, word.encode()) >= 0

        def pronunciation(word):
            if known(word):
                return word
            # Compose whole out-of-vocabulary words from model tokens. Never match a substring.
            # Prefer balanced constituents (за + цепи, уль + та) over isolated letters.
            if len(word) > 64:
                return None
            best = {0: (0, [])}
            for end in range(2, len(word) + 1):
                options = [
                    (cost + 100 + (12 // (end - start)), parts + [word[start:end]])
                    for start, (cost, parts) in best.items()
                    if end - start >= 2 and known(word[start:end])
                ]
                if options:
                    best[end] = min(options)
            return " ".join(best[len(word)][1]) if len(word) in best else None

        for phrase in dict.fromkeys(phrases):
            if bool(re.search("[а-яё]", phrase)) != (self.language == "ru"):
                continue
            tokens = [pronunciation(w) for w in phrase.split()]
            if all(tokens):
                candidates.setdefault(" ".join(tokens), []).append(phrase)
            else:
                missing.append(phrase)
        self.aliases = {}
        for spoken, aliases in candidates.items():
            if len(aliases) == 1:
                self.aliases[spoken] = aliases[0]
            else:
                missing.extend(aliases)
        grammar = json.dumps([*self.aliases, "[unk]"], ensure_ascii=False).encode()
        self.grammar_bytes = grammar
        self.restart()
        return missing

    def restart(self):
        self.drop_recognizer()
        self.rec = self.lib.vosk_recognizer_new_grm(self.model, 16000.0, self.grammar_bytes)
        if not self.rec:
            raise RuntimeError("Ошибка загрузки словаря")
        self.lib.vosk_recognizer_set_words(self.rec, 1)


    def partial(self):
        return json.loads(self.lib.vosk_recognizer_partial_result(self.rec)).get("partial","")

    def finish(self):
        data = json.loads(self.lib.vosk_recognizer_final_result(self.rec))
        raw = data.get("text","")
        data["text"] = self.aliases.get(raw, "[unk]" if raw else "")
        self.restart()
        return data

    def advance(self, pcm):
        result = self.lib.vosk_recognizer_accept_waveform(self.rec, pcm, len(pcm))
        if result < 0:
            raise RuntimeError("Ошибка распознавания")
        return result

    def accept(self, pcm):
        if self.advance(pcm):
            data = json.loads(self.lib.vosk_recognizer_result(self.rec))
            data["text"] = self.aliases.get(data.get("text", ""), data.get("text", ""))
            return data
        return None

    def drop_recognizer(self):
        if self.rec:
            self.lib.vosk_recognizer_free(self.rec)
            self.rec = None

    def close(self):
        self.drop_recognizer()
        if self.model:
            self.lib.vosk_model_free(self.model)
            self.model = None
        if hasattr(self, "search"):
            self.search.close()


def microphones(sd):
    hosts = sd.query_hostapis()
    return [
        (f"{hosts[d['hostapi']]['name']} · {d['name']}", i)
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0
    ]


def report(result, origin, emit):
    if result and result.get("text"):
        words = result.get("result") or []
        confidence = min((w.get("conf", 0.0) for w in words), default=0.0)
        ended = origin + words[-1].get("end", math.nan) if words else math.nan
        emit(normalize(result["text"]), confidence, ended)


CAPTURE_BLOCKS = 14
MAX_CAPTURE_AGE = CAPTURE_BLOCKS * 0.020  # seconds, measured from the first ADC sample


class Capture:
    def __init__(self, status, level, result, vocabulary, preload=None, diagnostics=None):
        self.diagnostics = diagnostics
        self.controls = (65, True)
        self.preload = preload
        self.status, self.level, self.result, self.vocabulary = status, level, result, vocabulary
        self.condition = threading.Condition()
        self.request = None
        self.serial = 0
        self.done = False
        self.thread = threading.Thread(target=self.run, daemon=True, name="VoskAudio")
        self.thread.start()

    def configure(self, options=None, phrases=()):
        with self.condition:
            self.serial += 1
            if options is not None:
                self.controls = (options["sensitivity"], options["noise"])
            self.request = (dict(options), tuple(phrases)) if options is not None else None
            self.condition.notify_all()
            return self.serial

    def run(self):
        model = None
        try:
            if self.preload:
                try:
                    model=NativeVosk(self.preload)
                except (OSError,RuntimeError):
                    pass  # Active capture retries with a visible status.
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.request is not None or self.done)
                    if self.done:
                        return
                    serial, (settings, phrases) = self.serial, self.request
                try:
                    if model is None or model.language != settings["language"]:
                        if model:
                            model.close()
                            model = None
                        self.status(serial, "Загрузка модели…")
                        model = NativeVosk(settings["language"])
                    missing = model.grammar(phrases)
                    self.vocabulary(serial, missing)
                    if serial == self.serial:
                        self.stream(serial, model, settings)
                except Exception as error:
                    self.status(serial, "Ожидание микрофона · " + str(error))
                    self.level(serial, 0)
                    with self.condition:
                        self.condition.wait_for(lambda: self.serial != serial or self.done, timeout=3)
        finally:
            if model:
                model.close()

    def stream(self, serial, model, settings):
        import sounddevice as sd

        # PortAudio caches device enumeration until reinitialization. This worker owns all streams.
        with DEVICE_LOCK:
            sd._terminate()
            sd._initialize()
            devices = dict(microphones(sd))
            name = settings["microphone"]
            if name and name not in devices:
                raise RuntimeError("Выбранное устройство отключено")
            device = devices.get(name)
            if not name:
                if not devices:
                    raise RuntimeError("Устройства ввода не найдены")
                device = next(
                    (
                        h["default_input_device"]
                        for h in sd.query_hostapis()
                        if h["name"] == "Windows WASAPI" and h["default_input_device"] >= 0
                    ),
                    None,
                )
            info = sd.query_devices(device, "input")
            rate = 16000
            try:
                sd.check_input_settings(device=device, channels=1, dtype="int16", samplerate=rate)
            except sd.PortAudioError:
                rate = int(info["default_samplerate"])
            frames = max(1, rate // 50)
            blocks = queue.Queue(maxsize=CAPTURE_BLOCKS)
            dropped = 0
            overflows = 0

            def callback(indata, count, clock, flags):
                nonlocal dropped, overflows
                if flags.input_overflow:
                    overflows += 1
                age = clock.currentTime - clock.inputBufferAdcTime
                if clock.inputBufferAdcTime <= 0 or not math.isfinite(age) or age < 0:
                    age = count / rate
                arrived = time.monotonic()
                start = arrived - age
                try:
                    blocks.put_nowait((bytes(indata), start, arrived))
                except queue.Full:
                    dropped += max(1, round(count / frames))

            stream = sd.RawInputStream(
                device=device,
                channels=1,
                dtype="int16",
                samplerate=rate,
                blocksize=frames,
                latency="low",
                callback=callback,
            )
        with stream:
            self.status(serial, "Слушает")
            from .endpoint import SpeechSegmenter
            segment = SpeechSegmenter(model,settings.get("mode","balanced"))
            seen_drops = seen_overflows = 0
            pending = bytearray()
            resampler = None
            last_level = 0.0
            while serial == self.serial and not self.done:
                try:
                    pcm, start, arrived = blocks.get(timeout=0.5)
                except queue.Empty:
                    raise RuntimeError("Нет данных с устройства")
                if not stream.active:
                    raise RuntimeError("Прерван поток аудио")
                current_drops, current_overflows = dropped, overflows
                dequeued = time.monotonic()
                if ((current_drops, current_overflows) != (seen_drops, seen_overflows)
                        or dequeued - start > MAX_CAPTURE_AGE):
                    # A gap invalidates both decoder state and the partial resampler frame.
                    # Discard queued audio instead of applying it after the worker catches up.
                    for _ in range(blocks.qsize()):
                        blocks.get_nowait()
                    seen_drops, seen_overflows = current_drops, current_overflows
                    model.restart()
                    segment = SpeechSegmenter(model, settings.get("mode", "balanced"))
                    pending.clear()
                    resampler = None
                    continue
                if rate != 16000:
                    pcm, resampler = audioop.ratecv(pcm, 2, 1, rate, 16000, resampler)
                cursor = start-len(pending)/32000
                pending.extend(pcm)
                while len(pending)>=640:
                    sensitivity, noise = self.controls
                    result = segment.feed(bytes(pending[:640]), cursor, sensitivity, noise)
                    if time.monotonic() - last_level >= .09:
                        rms, processed, threshold, voiced = segment.levels
                        db = 20 * math.log10(max(1, rms) / 32768)
                        self.level(serial, max(0, min(100, round((db + 62) * 100 / 56))))
                        if self.diagnostics:
                            self.diagnostics(serial, (rms, processed, threshold, voiced, sensitivity,
                                                      noise, settings["mode"], model.language,
                                                      info.get("name", name), rate,
                                                      segment.short_segments, segment.long_segments,
                                                      segment.floor, segment.vad_speech))
                        last_level = time.monotonic()
                    del pending[:640]
                    cursor += .02
                    if (result and serial == self.serial and time.monotonic() - start <= MAX_CAPTURE_AGE
                            and (dropped, overflows) == (seen_drops, seen_overflows)):
                        report(result,result["origin"],lambda *args:self.result(serial,*args))

    def close(self):
        with self.condition:
            self.done = True
            self.serial += 1
            self.condition.notify_all()
        self.thread.join(timeout=4)


DEVICE_LOCK = threading.Lock()


def list_devices():
    import sounddevice as sd

    with DEVICE_LOCK:
        return [name for name, _ in microphones(sd)]
