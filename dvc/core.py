from __future__ import annotations
import copy
import json
import math
import os
import re
import tempfile
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from .catalog import review_actions

VERSION = "1.2.1"
ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".local/share")) / "DotaVoiceControl"
ATTRS = ("Сила", "Ловкость", "Интеллект", "Универсальный")
KEYS = (
    [""]
    + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
    + [f"F{i}" for i in range(1, 25)]
    + [
        "SPACE",
        "TAB",
        "ENTER",
        "ESC",
        "BACKSPACE",
        "INSERT",
        "DELETE",
        "HOME",
        "END",
        "PAGEUP",
        "PAGEDOWN",
        "LEFT",
        "RIGHT",
        "UP",
        "DOWN",
        "-",
        "=",
        "[",
        "]",
        ";",
        "'",
        ",",
        ".",
        "/",
        "\\",
        "`",
    ]
    + [f"NUM{i}" for i in range(10)]
)
DEFAULTS = dict(
    mode="balanced",
    language="ru",
    microphone="",
    confidence=80,
    sensitivity=65,
    noise=True,
    repeat=True,
    cooldown=850,
    autostart=False,
    listen=True,
    emergency=False,
)


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("ё", "е").split())


def phrases(value):
    return list(dict.fromkeys(s for v in value.split(",") if (s := normalize(v))))


def safe_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            json.dump(value, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def default_state():
    return dict(schema=1, preset_revision=1, hero="pudge", settings=DEFAULTS.copy(), profiles={}, common={})


def library_dir():
    pointer = DATA / "library/current"
    if pointer.is_file():
        version = pointer.read_text(encoding="utf8").strip()
        if re.fullmatch(r"catalog-[a-zA-Z0-9_-]+", version):
            candidate = pointer.parent / version
            if (candidate / "catalog.json").is_file():
                return candidate
    return ROOT / "assets/catalog"


@dataclass(frozen=True)
class Action:
    id: str
    name: str
    key: str
    aliases: str
    group: str
    icon: str = ""
    upgrades: tuple = ()
    passive: bool = False
    innate: bool = False
    active_upgrade: str = ""


def common_defaults():
    for i, key in enumerate("ZXCVBN", 1):
        yield Action(f"inventory_{i}", f"Слот {i}", key, "", "items")
    for ident, name, key, words, group in [
        ("neutral", "Нейтральный предмет", "M", "", "items"),
        ("teleport", "Свиток телепортации", "T", "телепорт, teleport", "items"),
        ("attack", "Атака", "A", "атака, attack", "other"),
        ("stop", "Остановка", "S", "стой, stop", "other"),
        ("select", "Выбрать героя", "F1", "герой, hero", "other"),
        ("courier", "Выбрать курьера", "F2", "курьер, courier", "other"),
        ("deliver", "Доставить предметы", "", "", "other"),
        ("return", "Вернуть курьера", "", "", "other"),
    ]:
        yield Action(ident, name, key, words, group)


class Library:
    def __init__(self, directory):
        self.directory = Path(directory)
        raw = json.loads((self.directory / "catalog.json").read_text(encoding="utf8"))
        self.patch = raw["patch"]
        self.heroes = {h["id"]: h for h in raw["heroes"]}
        presets = json.loads((ROOT/"assets/default-commands.json").read_text(encoding="utf8"))
        self.common = tuple(common_defaults())
        self.base = {}
        for ident, hero in self.heroes.items():
            if not raw.get("reviewed_mechanics"):
                review_actions(hero["actions"], self.patch)
            self.base[ident] = [Action(**{**a, "upgrades": tuple(a.get("upgrades", ()))}, aliases=presets.get(a["id"], "") if not a["passive"] or a.get("active_upgrade") else "") for a in hero["actions"]]

    def actions(self, state, hero=None):
        hero = hero or state["hero"]
        local = state["profiles"].get(hero, {})
        result = []
        for base, overrides in [(self.base[hero], local), (self.common, state["common"])]:
            for a in base:
                override = overrides.get(a.id)
                result.append(replace(a, **override) if override else a)
            for ident, change in overrides.items():
                if ident.startswith("user_"):
                    result.append(Action(id=ident, **change))
        return result

    def validate(self, state, heroes=None):
        if state.get("schema") != 1 or state.get("hero") not in self.heroes:
            raise ValueError("Неизвестная версия профиля или герой")
        settings = state["settings"]
        if settings.get("mode","balanced") not in ("fast","balanced","precise"):
            raise ValueError("Неизвестный режим распознавания")
        if settings["language"] not in ("ru", "en") or not isinstance(settings["microphone"], str):
            raise ValueError("Некорректные настройки аудио")
        for k, lo, hi in [("confidence", 0, 100), ("sensitivity", 0, 100), ("cooldown", 100, 5000)]:
            if type(settings[k]) is not int or not lo <= settings[k] <= hi:
                raise ValueError("Некорректное значение " + k)
        if any(
            type(settings[k]) is not bool for k in ("noise", "repeat", "autostart", "listen", "emergency")
        ):
            raise ValueError("Некорректный переключатель")
        for ident in heroes if heroes is not None else self.heroes:
            for overrides in [state["profiles"].get(ident, {}), state["common"]]:
                if not isinstance(overrides, dict):
                    raise ValueError("Ожидается список назначений")
                for key, row in overrides.items():
                    custom = key.startswith("user_")
                    allowed = {"name", "group", "key", "aliases"} if custom else {"key", "aliases"}
                    if (
                        not isinstance(row, dict)
                        or row.keys() - allowed
                        or not all(isinstance(v, str) for v in row.values())
                    ):
                        raise ValueError("Повреждённое назначение")
                    if custom and (
                        row.keys() != allowed
                        or not row["name"].strip()
                        or row["group"] != ("other" if overrides is state["common"] else "extra")
                    ):
                        raise ValueError("Некорректное пользовательское действие")
                    if "key" in row and row["key"] not in KEYS:
                        raise ValueError("Выберите одну поддерживаемую клавишу")
            index_actions(self.actions(state, ident), self.heroes[ident]["name"])


def index_actions(actions, hero=""):
    index = {}
    for action in actions:
        for phrase in phrases(action.aliases):
            if not re.fullmatch(r"[^\W_]+(?:[ '-][^\W_]+)*", phrase, flags=re.UNICODE):
                raise ValueError(f"Проверьте текст команды «{phrase}»")
            if phrase in index:
                raise ValueError(f"{hero} · «{phrase}» уже назначена на «{index[phrase].name}»")
            index[phrase] = action
    return index


class Store:
    def __init__(self, library, path=None):
        self.lib = library
        self.path = Path(path or DATA / "settings.json")
        self.state = default_state()
        self.backup = self.path.with_suffix(self.path.suffix + ".bak")
        self.recovery = ""
        if not self.path.exists() and not self.backup.exists():
            return
        try:
            self.state = self._load(self.path)
        except (FileNotFoundError, ValueError, TypeError, KeyError, AttributeError):
            # Validate the backup before touching the original.
            try:
                self.state = self._load(self.backup)
            except (FileNotFoundError, ValueError, TypeError, KeyError, AttributeError) as exc:
                raise ValueError(f"Для восстановления нужна исправная копия {self.path.name}. "
                                 f"Исходные файлы сохранены в {self.path.parent}") from exc
            if self.path.exists():
                with tempfile.NamedTemporaryFile(dir=self.path.parent, prefix=self.path.name + ".damaged-",
                                                 delete=False) as out:
                    out.write(self.path.read_bytes())
                    out.flush()
                    os.fsync(out.fileno())
            safe_write(self.path, self.state)
            self.recovery = f"Загружена резервная копия {self.backup.name}"
        else:
            if not self.backup.exists():
                safe_write(self.backup, self.state)

    def _load(self, path):
        library = self.lib
        saved = json.loads(path.read_text(encoding="utf8"))
        if isinstance(saved, dict) and isinstance(saved.get("schema"), int) and saved["schema"] > 1:
            raise RuntimeError("Настройки созданы более новой версией приложения")
        saved["settings"] = {**DEFAULTS, **saved["settings"]}
        if saved.get("preset_revision",0)<1:
            # Preserve old assignments, including explicit empties. Remove only new
            # default phrases that would shadow an existing user binding.
            for hero in library.heroes:
                actions=library.actions(saved,hero)
                overrides=saved["profiles"].get(hero,{})
                taken={w for a in actions if a.group in ("items","other") or "aliases" in overrides.get(a.id,{}) for w in phrases(a.aliases)}
                for a in library.base[hero]:
                    if "aliases" not in overrides.get(a.id,{}) and taken.intersection(phrases(a.aliases)):
                        remaining=[w for w in phrases(a.aliases) if w not in taken]
                        saved["profiles"].setdefault(hero,{}).setdefault(a.id,{})["aliases"]=", ".join(remaining)
            saved["preset_revision"]=1
        library.validate(saved)
        return saved

    def commit(self, edit, all_heroes=False):
        new = copy.deepcopy(self.state)
        edit(new)
        self.lib.validate(new, None if all_heroes else [new["hero"]])
        first_write = not self.path.exists() and not self.backup.exists()
        safe_write(self.backup, new if first_write else self.state)
        try:
            safe_write(self.path, new)
        except OSError:
            if first_write:
                self.backup.unlink(missing_ok=True)
            raise
        self.state = new

    def export_profile(self, path):
        hero = self.state["hero"]
        safe_write(
            path,
            dict(format="dvc-profile", version=1, hero=hero, actions=self.state["profiles"].get(hero, {})),
        )

    def import_profile(self, path):
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if (
            not isinstance(obj, dict)
            or obj.get("format") != "dvc-profile"
            or obj.get("version") != 1
            or obj.get("hero") not in self.lib.heroes
            or not isinstance(obj.get("actions"), dict)
        ):
            raise ValueError("Файл не является профилем Dota Voice Control")

        def edit(state):
            state["hero"] = obj["hero"]
            state["profiles"][obj["hero"]] = obj["actions"]

        self.commit(edit)


@dataclass
class Event:
    text: str
    confidence: float
    action: str
    key: str
    status: str
    ok: bool
    test: bool
    latency: int
    clock: str
    recognition_ms: int
    input_ms: float | None


MAX_COMMAND_AGE_S = 1.25


class Dispatcher:
    def __init__(self, send, foreground, clock=time.monotonic):
        self.send = send
        self.foreground = foreground
        self.clock = clock
        self.recent = {}

    def evaluate(self, text, confidence, ended_at, index, settings, *, enabled, test):
        now = self.clock()
        phrase = normalize(text)
        action = index.get(phrase)
        input_ms = None
        ok = False
        if not enabled:
            reason = "Распознавание приостановлено"
        elif not math.isfinite(ended_at) or not 0 <= now - ended_at <= MAX_COMMAND_AGE_S:
            reason = "Устаревший результат"
        elif not action:
            reason = "Фраза вне словаря"
        elif not math.isfinite(confidence) or confidence < settings["confidence"] / 100:
            reason = "Низкая уверенность"
        elif not action.key:
            reason = "Клавиша не назначена"
        elif (
            settings["repeat"] and now - self.recent.get(action.id, -math.inf) < settings["cooldown"] / 1000
        ):
            reason = "Повтор команды"
        elif not test and not self.foreground():
            reason = "Окно Dota 2 не активно"
        else:
            try:
                if not test:
                    started = self.clock()
                    if started - ended_at > MAX_COMMAND_AGE_S:
                        raise ValueError("Устаревший результат")
                    self.send(action.key)
                    input_ms = (self.clock() - started) * 1000
                self.recent[action.id] = now
                reason, ok = ("Распознано в тесте" if test else "Клавиша отправлена"), True
            except (OSError, ValueError) as exc:
                reason = str(exc)
        return Event(
            text,
            confidence,
            action.name if action else "",
            action.key if action else "",
            reason,
            ok,
            test,
            max(0, round((self.clock() - ended_at) * 1000)) if math.isfinite(ended_at) else 0,
            time.strftime("%H:%M:%S"),
            max(0, round((now - ended_at) * 1000)) if math.isfinite(ended_at) else 0,
            input_ms,
        )
