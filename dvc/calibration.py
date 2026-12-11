"""Local microphone calibration using level readings and final recognizer scores."""

import math
from statistics import median
from time import monotonic

from PySide6 import QtCore as C, QtWidgets as W

from .core import normalize
from .widgets import button, label


def dbfs(rms):
    return f"{20 * math.log10(rms / 32768):.1f}" if rms else "−∞"


def sensitivity_for(background, normal, quiet):
    # Put the admission level between the room level and the softer voice sample.
    voice = min(normal, quiet)
    target = math.sqrt(max(1, background) * voice)
    # Inverse of SpeechSegmenter.feed's slider-to-dBFS conversion.
    decibels = 20 * math.log10(target / 32768)
    return max(0, min(100, round((-30 - decibels) / .32)))


def confidence_for(scores):
    # Allow five percentage points below the weakest correctly decoded prompt.
    return max(0, math.floor(min(scores) * 100 + 1e-9) - 5)


class CalibrationDialog(W.QDialog):
    sensitivity_preview = C.Signal(int)
    duration = 3.0
    stages = ("input", "silence", "normal", "quiet", "phrases", "review")
    titles = ("Проверка микрофона", "Фоновый шум", "Обычный голос",
              "Тихий голос", "Команды героя", "Рекомендации")
    instructions = {
        "input": "Скажите несколько слов и проверьте, что входной уровень меняется.",
        "silence": "Нажмите «Начать замер» и сохраняйте тишину три секунды.",
        "normal": "Нажмите «Начать замер» и три секунды говорите обычным игровым голосом.",
        "quiet": "Нажмите «Начать замер» и три секунды говорите тише, чем обычно.",
    }

    def __init__(self, parent, hero_phrases, settings):
        super().__init__(parent)
        self.setWindowTitle("Калибровка микрофона")
        self.setModal(True)
        self.setMinimumWidth(490)
        self.settings = dict(settings)
        self.manual_requested = False
        self.stage = "input"
        self.last_frame = None
        self.input_frames = 0
        self.started = None
        self.samples = []
        self.levels = {}
        self.scores = []
        self.recommendations = {}
        self.prompts = []
        self.set_phrases(hero_phrases)

        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        self.title = label("", "cardtitle")
        self.instruction = label()
        self.meter = label("Ожидание данных микрофона…")
        self.feedback = label()
        for field in (self.title, self.instruction, self.meter, self.feedback):
            field.setWordWrap(True)
            layout.addWidget(field)
        row = W.QHBoxLayout()
        row.addWidget(button("Ручная настройка", self.manual))
        row.addStretch()
        row.addWidget(button("Отмена", self.reject))
        self.next = button("", self.advance, role="primary")
        self.next.setDefault(True)
        row.addWidget(self.next)
        layout.addLayout(row)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.check_stream)
        self.timer.start(250)
        self.show_stage()

    def set_phrases(self, phrases):
        choices = list(dict.fromkeys(p for item in phrases if (p := normalize(item))))
        # A profile with just one or two available aliases can still supply three trials.
        prompts = (choices * 3)[:3]
        if prompts != self.prompts:
            self.prompts = prompts
            self.scores.clear()
            if self.stage in ("phrases", "review"):
                self.stage = "phrases"
                self.recommendations.clear()
                self.show_stage()

    def manual(self):
        self.manual_requested = True
        self.reject()

    def done(self, result):
        self.timer.stop()
        super().done(result)

    def show_stage(self):
        i = self.stages.index(self.stage)
        self.title.setText(f"Шаг {i + 1} из {len(self.stages)} · {self.titles[i]}")
        self.feedback.clear()
        self.instruction.setText(self.instructions.get(self.stage, ""))
        self.next.setEnabled(True)
        if self.stage == "input":
            self.next.setText("Далее")
            self.next.setEnabled(self.input_frames >= 3)
        elif self.stage in ("silence", "normal", "quiet"):
            self.next.setText("Начать замер")
        elif self.stage == "phrases":
            self.next.setText("Ожидание команды")
            self.next.setEnabled(False)
            if self.prompts:
                index = len(self.scores)
                self.instruction.setText(
                    f"Произнесите команду {index + 1} из {len(self.prompts)} "
                    f"и сделайте паузу\n«{self.prompts[index]}»"
                )
            else:
                self.instruction.setText("В словаре героя нет доступных команд для выбранного языка. "
                                         "Откройте ручную настройку и проверьте фразы.")
        else:
            self.next.setText("Применить")
            sensitivity = self.recommendations["sensitivity"]
            confidence = self.recommendations["confidence"]
            self.instruction.setText(
                f"Чувствительность  {self.settings['sensitivity']}% → {sensitivity}%\n"
                f"Порог уверенности  {self.settings['confidence']}% → {confidence}%"
            )
            results = ", ".join(f"«{p}» {s:.0%}" for p, s in zip(self.prompts, self.scores))
            self.feedback.setText(
                f"Фон {dbfs(self.levels['silence'])} · обычный голос {dbfs(self.levels['normal'])} · "
                f"тихий голос {dbfs(self.levels['quiet'])} дБFS\nРаспознано: {results}"
            )

    def advance(self):
        if self.stage == "review":
            self.accept()
        elif self.stage == "input" and self.input_frames >= 3:
            self.stage = "silence"
            self.show_stage()
        elif self.stage in ("silence", "normal", "quiet") and self.started is None:
            self.started = monotonic()
            self.samples.clear()
            self.next.setEnabled(False)
            self.feedback.setText("Идёт замер…")

    def observe(self, raw_rms, background_rms, voiced):
        if not all(math.isfinite(v) and 0 <= v <= 32768 for v in (raw_rms, background_rms)):
            return
        now = monotonic()
        if self.last_frame is not None and now - self.last_frame > 1.5:
            self.disconnected()
        self.last_frame = now
        self.meter.setText(f"Вход {dbfs(raw_rms)} дБFS · фон {dbfs(background_rms)} дБFS · "
                           f"речевой кадр (VAD): {'да' if voiced else 'нет'}")
        if self.stage == "input":
            self.input_frames += int(raw_rms > 0)
            self.next.setEnabled(self.input_frames >= 3)
            if self.input_frames >= 3:
                self.feedback.setText("Сигнал поступает.")
        if self.started is None:
            return
        self.samples.append((raw_rms, voiced))
        remaining = self.duration - (now - self.started)
        if remaining > 0:
            self.feedback.setText(f"Идёт замер · осталось {remaining:.1f} с")
        else:
            self.finish_measurement()

    def finish_measurement(self):
        self.started = None
        samples, self.samples = self.samples, []
        self.next.setEnabled(True)
        if len(samples) < 12:
            self.feedback.setText("Недостаточно данных микрофона. Повторите замер.")
            return
        if self.stage == "silence":
            if sum(voiced for _, voiced in samples) > len(samples) / 4:
                self.feedback.setText("Во время замера обнаружена речь. Повторите в тишине.")
                return
            self.levels["silence"] = median(raw for raw, _ in samples)
        else:
            # Measure speech above room noise even if the current gate rejects a quiet voice.
            floor = max(12, self.levels["silence"] * 1.65)
            speech = [raw for raw, voiced in samples if voiced and raw > floor]
            if len(speech) < 4:
                self.feedback.setText("Голос не выделяется на фоне шума. "
                                      "Поднесите микрофон ближе и повторите замер.")
                return
            self.levels[self.stage] = median(speech)
        i = self.stages.index(self.stage)
        self.stage = self.stages[i + 1]
        if self.stage == "phrases":
            self.sensitivity_preview.emit(self.measured_sensitivity())
        self.show_stage()

    def measured_sensitivity(self):
        return sensitivity_for(self.levels["silence"], self.levels["normal"], self.levels["quiet"])

    def heard(self, text, confidence):
        if self.stage != "phrases" or not self.prompts:
            return
        phrase = normalize(text)
        if phrase != self.prompts[len(self.scores)]:
            self.feedback.setText(f"Получено «{phrase or '—'}». Повторите показанную команду.")
            return
        if not math.isfinite(confidence) or not 0 < confidence <= 1:
            self.feedback.setText("Нет оценки уверенности. Повторите команду.")
            return
        if confidence < .5:
            self.feedback.setText("Низкая уверенность. Повторите команду или перейдите к ручной настройке.")
            return
        self.scores.append(confidence)
        if len(self.scores) == len(self.prompts):
            self.recommendations = {"sensitivity": self.measured_sensitivity(),
                                    "confidence": confidence_for(self.scores)}
            self.stage = "review"
        self.show_stage()
        if self.stage == "phrases":
            self.feedback.setText(f"Распознано «{phrase}» · уверенность {confidence:.0%}")

    def check_stream(self):
        if self.last_frame is not None and monotonic() - self.last_frame > 1.5:
            self.disconnected()

    def disconnected(self, reason="Нет данных с микрофона"):
        self.last_frame = None
        self.meter.setText(str(reason))
        if self.stage == "review":
            return  # The complete measurements are available for review offline.
        if self.stage == "phrases":
            self.sensitivity_preview.emit(self.settings["sensitivity"])
        self.started = None
        self.samples.clear()
        self.levels.clear()
        self.scores.clear()
        self.recommendations.clear()
        self.input_frames = 0
        self.stage = "input"
        self.show_stage()
        self.feedback.setText("Проверьте подключение. После восстановления сигнала начните замеры заново.")
