from __future__ import annotations
from collections import deque
from ctypes import wintypes
from pathlib import Path
import math
import threading
import time
import uuid
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from .core import DATA, KEYS, ROOT, VERSION, Dispatcher, Library, index_actions, phrases
from .calibration import CalibrationDialog
from .catalog import activate_library, update_library
from . import platform_win as win
from .speech import Capture, list_devices
from .widgets import (
    ACCENT,
    MUTED,
    GREEN,
    ICONS,
    Banner,
    HeroPicker,
    Meter,
    box,
    button,
    divider,
    heading,
    icon,
    label,
    panel,
    symbol,
)

NAV = [
    ("Главная", "layout-dashboard"),
    ("Герои", "swords"),
    ("Предметы", "backpack"),
    ("Доп. команды", "keyboard"),
    ("Настройки", "settings-2"),
    ("Тестирование", "flask-conical"),
    ("Журнал событий", "list-checks"),
]
TABS = [("main", "Основные"), ("extra", "Дополнительные"), ("scepter", "Scepter"), ("shard", "Shard")]


class Signals(C.QObject):
    status = C.Signal(int, str)
    level = C.Signal(int, int)
    diagnostics = C.Signal(int, object)
    dispatched = C.Signal(int, object)
    vocabulary = C.Signal(int, list)
    updated = C.Signal(str, str)
    progress = C.Signal(str)


class Hotkeys(C.QAbstractNativeEventFilter):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.registered = []
        if win.IS_WIN:
            for ident, mods, key in [(win.TOGGLE, 3, 0x77), (win.PANIC, 6, 0x7B)]:
                if win.register(None, ident, mods | 0x4000, key):
                    self.registered.append(ident)

    def nativeEventFilter(self, event_type, message):
        if win.IS_WIN:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x312 and msg.wParam in self.registered:
                if msg.wParam == win.PANIC:
                    self.window.panic()
                else:
                    self.window.toggle(global_key=True)
                return True, 0
        return False, 0

    def close(self):
        if win.IS_WIN:
            for ident in self.registered:
                win.unregister(None, ident)


class Window(W.QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.setWindowTitle("Dota Voice Control")
        self.setWindowIcon(G.QIcon(str(ICONS / "app.ico")))
        screen = W.QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(920, screen.width()), min(560, screen.height() - 40))
        self.resize(min(1390, screen.width() - 24), min(860, screen.height() - 54))
        self.page = 1
        self.hero_query = ""
        self.tab = "main"
        self.messages = deque(maxlen=240)
        self.events = deque(maxlen=240)
        self.last = None
        self.last_sent = None
        self.missing = []
        self.calibration = None
        self.update_busy = False
        self.update_text = ""
        self.closing = False
        self.emergency = store.state["settings"]["emergency"]
        self.active = store.state["settings"]["listen"] and not self.emergency
        self.level = 0
        self.mic_state = "Пауза"
        self.views = {}
        self.timer_tick = (time.monotonic(), time.process_time())
        self.signals = Signals()
        self.signals.status.connect(self.audio_status)
        self.signals.diagnostics.connect(self.show_diagnostics)
        self.signals.level.connect(self.audio_level)
        self.signals.dispatched.connect(self.display_event)
        self.gate = threading.Lock()
        self.routing = None
        self.signals.vocabulary.connect(self.grammar_status)
        self.signals.progress.connect(self.update_progress)
        self.signals.updated.connect(self.update_finished)
        self.capture = Capture(
            self.signals.status.emit,
            self.signals.level.emit,
            self.recognized,
            self.signals.vocabulary.emit,
            diagnostics=self.signals.diagnostics.emit,
            preload=self.settings["language"],
        )
        self.dispatch = Dispatcher(win.press, win.dota_active)
        self.reindex()
        self.setup_frame()
        self.tray = W.QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Dota Voice Control")
        self.tray_menu = W.QMenu(self)
        self.tray_menu.addAction("Открыть приложение", self.restore)
        self.tray_menu.addAction("Включить / пауза", lambda: self.toggle(global_key=True))
        self.tray_menu.addAction("Аварийное отключение", self.panic)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Выход", self.quit_app)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(
            lambda reason: self.restore()
            if reason in (W.QSystemTrayIcon.Trigger, W.QSystemTrayIcon.DoubleClick)
            else None
        )
        if W.QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.hotkeys = Hotkeys(self)
        W.QApplication.instance().installNativeEventFilter(self.hotkeys)
        self.log("Профиль загружен", self.hero["name"], "swords")
        if self.store.recovery:
            self.log("Восстановление настроек", self.store.recovery)
        if win.IS_WIN and len(self.hotkeys.registered) != 2:
            self.log("Горячая клавиша занята", "Проверьте сочетания в настройках", "circle-x")
        self.render()
        self.configure()
        self.poll = C.QTimer(self)
        self.poll.timeout.connect(self.refresh_stats)
        self.poll.start(1000)
        self.refresh_stats()

    @property
    def settings(self):
        return self.store.state["settings"]

    @property
    def hero(self):
        return self.store.lib.heroes[self.store.state["hero"]]

    def reindex(self):
        self.actions = self.store.lib.actions(self.store.state)
        self.index = index_actions(self.actions)

    def setup_frame(self):
        root = W.QWidget()
        root.setObjectName("base")
        self.setCentralWidget(root)
        outer = box(root, gap=0)
        main = box(vertical=False, gap=0)
        outer.addLayout(main, 1)
        sidebar = W.QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(187)
        sl = box(sidebar, gap=5, margins=(13, 20, 13, 14))
        brand = box(vertical=False, gap=8)
        mark = label()
        mark.setPixmap(
            G.QPixmap(str(ICONS / "mark.png")).scaled(
                39, 39, C.Qt.KeepAspectRatio, C.Qt.SmoothTransformation
            )
        )
        brand.addWidget(mark)
        names = box(gap=0)
        names.addWidget(label("DOTA VOICE", "brand"))
        names.addWidget(label("CONTROL", "brandSub"))
        brand.addLayout(names)
        brand.addStretch()
        sl.addLayout(brand)
        sl.addSpacing(28)
        sl.addWidget(label("УПРАВЛЕНИЕ", "section"))
        sl.addSpacing(4)
        self.nav = []
        for i, (name, glyph) in enumerate(NAV):
            if i == 4:
                sl.addSpacing(14)
                sl.addWidget(divider())
                sl.addSpacing(13)
                sl.addWidget(label("СИСТЕМА", "section"))
                sl.addSpacing(4)
            b = button("  " + name, lambda _, i=i: self.navigate(i), glyph, "nav")
            self.nav.append(b)
            sl.addWidget(b)
        sl.addStretch()
        sl.addWidget(button("  Аварийный стоп", self.panic, "circle-stop", "danger", "#f4917d"))
        sl.addWidget(label("Ctrl + Shift + F12", "small"), alignment=C.Qt.AlignCenter)
        main.addWidget(sidebar)
        right = box(gap=0)
        main.addLayout(right, 1)
        bar = W.QWidget()
        bar.setObjectName("topbar")
        top = box(bar, vertical=False, gap=10, margins=(22, 10, 22, 10))
        top.addWidget(symbol("command", "#adb4bc", 15))
        top.addWidget(label("Рабочая область", "muted"))
        top.addWidget(symbol("chevron-right", "#646c76", 12))
        self.breadcrumb = label()
        top.addWidget(self.breadcrumb)
        top.addStretch()
        self.game = label("Dota 2", "muted")
        top.addWidget(symbol("monitor", MUTED, 15))
        top.addWidget(self.game)
        top.addSpacing(8)
        self.voice = button("", self.toggle, role="primary")
        top.addWidget(self.voice)
        right.addWidget(bar)
        right.addWidget(divider())
        self.content = box(gap=0)
        right.addLayout(self.content, 1)
        foot = W.QWidget()
        foot.setObjectName("footer")
        footer = box(foot, vertical=False, gap=9, margins=(16, 6, 18, 6))
        self.foot_hero = label("", "small")
        self.foot_mic = label("", "small")
        self.foot_dictionary = label("", "small")
        footer.addWidget(symbol("circle-dot", ACCENT, 12))
        footer.addWidget(self.foot_hero)
        footer.addSpacing(12)
        footer.addWidget(symbol("mic", MUTED, 12))
        footer.addWidget(self.foot_mic)
        footer.addStretch()
        footer.addWidget(self.foot_dictionary)
        footer.addWidget(label("  |  v" + VERSION, "small"))
        outer.addWidget(divider())
        outer.addWidget(foot)

    def configure(self):
        self.level = 0
        self.missing = []
        self.mic_state = "Загрузка…" if self.active else ("Аварийный стоп" if self.emergency else "Пауза")
        with self.gate:
            self.dispatch.recent.clear()
            calibrating = self.calibration is not None
            listening = self.active or calibrating
            self.serial = self.capture.configure(self.settings if listening else None, self.index)
            self.routing = (self.serial, listening, calibrating or self.page == 5, self.index, self.settings)
        if "diagnostics" in self.views:
            self.views["diagnostics"].setText(self.mic_state)
        self.refresh_audio()

    def log(self, title, detail="", glyph="activity"):
        self.messages.appendleft((time.strftime("%H:%M:%S"), title, detail, glyph))
        self.fill_log()

    def set_option(self, key, value, refresh=True):
        if self.settings[key] == value:
            return True
        changed_registry = False
        try:
            if key == "autostart":
                win.set_autostart(value)
                changed_registry = True
            self.store.commit(lambda s: s["settings"].update({key: value}))
        except (ValueError, OSError) as exc:
            if changed_registry:
                try:
                    win.set_autostart(self.settings[key])
                except OSError as rollback:
                    self.error(f"{exc} · Восстановление автозапуска: {rollback}")
                    return False
            self.error(str(exc))
            return False
        if self.routing:
            with self.gate:
                self.routing=(*self.routing[:4],self.settings)
        if key in ("sensitivity", "noise"):
            self.capture.controls = (self.settings["sensitivity"], self.settings["noise"])
        elif refresh and key not in ("confidence", "cooldown", "repeat"):
            self.configure()
        return True

    def toggle(self, checked=False, global_key=False):
        if self.calibration is not None or (self.emergency and global_key):
            return
        next_state = not self.active
        changes = {"emergency": False}
        if self.page != 5:
            changes["listen"] = next_state
        try:
            self.store.commit(lambda state: state["settings"].update(changes))
        except OSError as exc:
            self.error(str(exc))
            return
        self.active = next_state
        self.emergency = False
        self.configure()
        self.log(
            "Микрофон включён" if self.active else "Распознавание на паузе",
            "Тестирование" if self.page == 5 else "Голосовое управление",
            "mic" if self.active else "mic-off",
        )

    def panic(self):
        if self.calibration is not None:
            self.calibration.reject()
            self.calibration = None
        self.active = False
        self.emergency = True
        self.configure()
        try:
            self.store.commit(lambda state: state["settings"].update(listen=False, emergency=True))
        except OSError as exc:
            self.error(str(exc))
        self.log("Аварийное отключение", "Возобновление — кнопкой микрофона", "circle-stop")

    def navigate(self, target):
        if target == self.page:
            return
        crossing_test = target == 5 or self.page == 5
        self.page = target
        if crossing_test:
            self.active = self.settings["listen"] and not self.emergency
            self.configure()
        self.render()

    def render(self):
        self.views = {}
        if self.content.count():
            previous = self.content.takeAt(0).widget()
            previous.hide()
            previous.deleteLater()
        for i, b in enumerate(self.nav):
            b.setObjectName("navSelected" if i == self.page else "nav")
            b.setIcon(icon(NAV[i][1], ACCENT if i == self.page else MUTED))
            b.style().unpolish(b)
            b.style().polish(b)
        self.breadcrumb.setText(NAV[self.page][0])
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(W.QFrame.NoFrame)
        body = W.QWidget()
        body.setObjectName("base")
        wrap = box(body, gap=16, margins=(21, 19, 21, 17))
        title = box(vertical=False)
        name = [
            "Главная",
            "Профиль героя",
            "Предметы",
            "Дополнительные команды",
            "Настройки",
            "Тестирование",
            "Журнал событий",
        ][self.page]
        title.addWidget(label(name, "title"))
        title.addStretch()
        show_roster = self.page == 1 and self.width() >= 1220
        if self.page == 0 or (self.page == 1 and not show_roster):
            title.addWidget(button("  Выбрать героя", self.pick, "swords"))
        if self.page == 6:
            title.addWidget(button("Очистить журнал", self.clear_log, "x"))
        wrap.addLayout(title)
        if self.page in (0, 1):
            columns = box(vertical=False, gap=15)
            wrap.addLayout(columns)
            if show_roster:
                columns.addWidget(self.hero_roster())
            left = box(gap=14)
            columns.addLayout(left, 1)
            left.addWidget(Banner(self.hero, self.store.lib))
            if self.page == 1:
                left.addWidget(self.editor("hero"))
            else:
                left.addWidget(self.dashboard())
            left.addStretch()
            side = W.QWidget()
            side.setFixedWidth(255 if self.width() < 1450 else 277)
            sr = box(side, gap=14)
            sr.addWidget(self.audio_panel())
            sr.addWidget(self.log_panel())
            sr.addStretch()
            columns.addWidget(side)
        elif self.page in (2, 3):
            wrap.addWidget(self.editor("items" if self.page == 2 else "other"))
        elif self.page == 4:
            self.settings_page(wrap)
        elif self.page == 5:
            self.test_page(wrap)
        else:
            wrap.addWidget(self.history())
        wrap.addStretch()
        scroll.setWidget(body)
        self.content.addWidget(scroll)
        self.refresh_audio()
        self.fill_log()
        self.refresh_last()

    def hero_roster(self):
        card, layout = panel(gap=9, pad=9)
        card.setFixedWidth(172)
        layout.addWidget(label(f"Герои ({len(self.store.lib.heroes)})", "cardtitle"))
        search = W.QLineEdit(self.hero_query)
        search.setPlaceholderText("Поиск героя…")
        search.addAction(icon("search"), W.QLineEdit.LeadingPosition)
        layout.addWidget(search)
        roster = W.QListWidget()
        roster.setIconSize(C.QSize(38, 24))
        roster.setHorizontalScrollBarPolicy(C.Qt.ScrollBarAlwaysOff)
        layout.addWidget(roster, 1)
        for hero in self.store.lib.heroes.values():
            item = W.QListWidgetItem(G.QIcon(str(self.store.lib.directory / hero["portrait"])), hero["name"])
            item.setData(C.Qt.UserRole, hero["id"])
            item.setToolTip(hero["name"])
            roster.addItem(item)
            if hero["id"] == self.hero["id"]:
                roster.setCurrentItem(item)
        def filter_roster(query):
            self.hero_query = query
            for i in range(roster.count()):
                item = roster.item(i)
                item.setHidden(query.casefold().strip() not in item.text().casefold())
        def select(item):
            if item and item.data(C.Qt.UserRole) != self.hero["id"]:
                self.choose(item.data(C.Qt.UserRole))
        filter_roster(self.hero_query)
        roster.scrollToItem(roster.currentItem(), W.QAbstractItemView.PositionAtCenter)
        search.textChanged.connect(filter_roster)
        roster.itemClicked.connect(select)
        roster.itemActivated.connect(select)
        return card

    def pick(self):
        picker = HeroPicker(self.store.lib, self.store.state["hero"], self)
        if picker.exec() and picker.selected:
            self.choose(picker.selected)

    def choose(self, ident):
        self.store.commit(lambda s: s.update(hero=ident))
        self.tab = "main"
        self.reindex()
        self.configure()
        self.log("Профиль загружен", self.hero["name"], "swords")
        self.render()

    def editor(self, group):
        w, l = panel(gap=10, pad=14)
        title = heading(
            {"hero": "Способности", "items": "Слоты инвентаря", "other": "Игровые действия"}[group],
            {"hero": "zap", "items": "backpack", "other": "keyboard"}[group],
        )
        l.addLayout(title)
        if group == "hero":
            tabs = box(vertical=False, gap=5)
            for tag, name in TABS:
                b = button(
                    name,
                    lambda _, t=tag: self.show_tab(t),
                    role="tabSelected" if self.tab == tag else "tab",
                )
                tabs.addWidget(b)
            tabs.addStretch()
            l.addLayout(tabs)
            rows = [a for a in self.actions if a.group == self.tab or self.tab in a.upgrades]
        else:
            rows = [a for a in self.actions if a.group == group]
        l.addWidget(divider())
        caption = label("Назначьте клавишу и введите голосовые команды через запятую.", "muted")
        caption.setWordWrap(True)
        l.addWidget(caption)
        if not rows:
            l.addWidget(label("Для этого раздела способностей нет.", "muted"))
        for a in rows:
            row = W.QFrame()
            row.setObjectName("row")
            r = box(row, vertical=False, gap=9, margins=(9, 8, 7, 8))
            if a.icon:
                art = label()
                art.setPixmap(
                    G.QPixmap(str(self.store.lib.directory / a.icon)).scaled(
                        37, 37, C.Qt.KeepAspectRatio, C.Qt.SmoothTransformation
                    )
                )
                art.setFixedSize(37, 37)
            else:
                art = symbol(
                    "backpack" if group == "items" else ("gem" if a.innate else "command"), ACCENT, 25
                )
            r.addWidget(art)
            ident = box(gap=1)
            name = label(a.name, "strong")
            name.setWordWrap(True)
            name.setToolTip(a.name)
            ident.addWidget(name)
            subtype = (
                "Активируется: " + a.active_upgrade.title()
                if a.active_upgrade
                else "Врождённая"
                if a.innate
                else "Пассивная"
                if a.passive
                else "Ультимейт"
                if a.key == "R" and group == "hero"
                else "Способность"
                if group == "hero"
                else "Горячая клавиша"
            )
            ident.addWidget(label(subtype, "small"))
            r.addLayout(ident, 4)
            key = W.QComboBox()
            key.setAccessibleName("Клавиша · " + a.name)
            for k in KEYS:
                key.addItem(k or "—", k)
            key.setCurrentIndex(KEYS.index(a.key))
            key.setFixedWidth(66)
            field = W.QLineEdit(a.aliases)
            field.setAccessibleName("Голосовые команды · " + a.name)
            field.setPlaceholderText("Слова через запятую")
            field.setMaxLength(2147483647)
            common = a.group in ("items", "other")
            key.currentIndexChanged.connect(
                lambda idx, a=a, k=key, c=common: self.edit_value(a, c, "key", k.itemData(idx), k)
            )
            field.editingFinished.connect(
                lambda a=a, f=field, c=common: self.edit_value(
                    a, c, "aliases", ", ".join(phrases(f.text())), f
                )
            )
            r.addWidget(key)
            r.addWidget(field, 8)
            clear = button("", lambda _, a=a, f=field, c=common: self.clear_row(a, f, c), "x", "icon")
            clear.setToolTip("Удалить действие" if a.id.startswith("user_") else "Очистить команды")
            if group=="hero" and not a.id.startswith("user_"):
                restore=button("",lambda _,ident=a.id:self.restore_defaults(ident),"undo-2","icon")
                restore.setToolTip("Восстановить стандартное назначение")
                r.addWidget(restore)
            r.addWidget(clear)
            l.addWidget(row)
        if group == "hero":
            tools = box(vertical=False, gap=6)
            tools.addWidget(button("Действие", lambda: self.add_custom(False), "plus"))
            tools.addWidget(button("Сброс профиля",lambda:self.restore_defaults(None),"undo-2"))
            tools.addStretch()
            tools.addWidget(button("Импорт", self.import_file, "download"))
            tools.addWidget(button("Экспорт", self.export_file, "upload"))
            l.addLayout(tools)
        elif group == "other":
            l.addWidget(
                button("Добавить действие", lambda: self.add_custom(True), "plus"), alignment=C.Qt.AlignLeft
            )
        return w

    def restore_defaults(self,ident):
        if ident is None and W.QMessageBox.question(self,"Сброс профиля","Вернуть стандартные клавиши и команды героя и удалить его пользовательские действия?")!=W.QMessageBox.Yes:
            return
        def edit(state):
            if ident is None:
                state["profiles"].pop(state["hero"],None)
            else:
                state["profiles"].get(state["hero"],{}).pop(ident,None)
        try:
            self.store.commit(edit)
        except (ValueError,OSError) as exc:
            self.error(str(exc))
            return
        self.reindex()
        self.configure()
        self.render()

    def show_tab(self, tab):
        self.tab = tab
        self.render()

    def edit_value(self, a, common, field, value, control):
        live = next((x for x in self.actions if x.id == a.id), None)
        if live is None:
            return
        restored = getattr(live, field)
        if value != restored:

            def edit(state):
                dest = state["common"] if common else state["profiles"].setdefault(state["hero"], {})
                dest.setdefault(a.id, {})[field] = value

            try:
                self.store.commit(edit, common)
            except (ValueError, OSError) as exc:
                with C.QSignalBlocker(control):
                    if field == "aliases":
                        control.setText(restored)
                    else:
                        control.setCurrentIndex(KEYS.index(restored))
                self.error(str(exc))
                return
            self.reindex()
            self.configure()
            self.log("Назначение сохранено", a.name, "circle-check")
        if field == "aliases" and control.text() != value:
            control.setText(value)

    def clear_row(self, a, field, common):
        if a.id.startswith("user_"):

            def remove(s):
                (s["common"] if common else s["profiles"][s["hero"]]).pop(a.id, None)

            self.store.commit(remove, common)
            self.reindex()
            self.configure()
            self.render()
        else:
            field.clear()
            self.edit_value(a, common, "aliases", "", field)

    def add_custom(self, common):
        name, ok = W.QInputDialog.getText(self, "Пользовательское действие", "Название действия")
        if not ok or not name.strip():
            return

        def edit(state):
            dest = state["common"] if common else state["profiles"].setdefault(state["hero"], {})
            dest["user_" + uuid.uuid4().hex] = dict(
                name=name.strip(), key="", aliases="", group="other" if common else "extra"
            )

        self.store.commit(edit, common)
        self.reindex()
        self.tab = "extra"
        self.configure()
        self.render()

    def export_file(self):
        path, _ = W.QFileDialog.getSaveFileName(
            self, "Экспорт профиля", self.hero["id"] + ".json", "Профиль (*.json)"
        )
        if path:
            try:
                self.store.export_profile(path)
                self.log("Профиль экспортирован", self.hero["name"], "upload")
            except OSError as exc:
                self.error(str(exc))

    def import_file(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Импорт профиля", "", "Профиль (*.json)")
        if path:
            try:
                self.store.import_profile(path)
                self.reindex()
                self.configure()
                self.tab = "main"
                self.log("Профиль импортирован", self.hero["name"], "download")
                self.render()
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.error(str(exc))

    def error(self, text):
        W.QMessageBox.warning(self, "Dota Voice Control", text)

    def audio_panel(self):
        w, l = panel(gap=10, pad=14)
        l.addLayout(heading("Микрофон", "mic"))
        devices = W.QComboBox()
        devices.setAccessibleName("Микрофон")
        devices.addItem("По умолчанию в Windows", "")
        try:
            names = list_devices()
        except Exception as exc:
            names = []
            devices.setToolTip(str(exc))
        if self.settings["microphone"] and self.settings["microphone"] not in names:
            names.append(self.settings["microphone"])
        for name in names:
            devices.addItem(name, name)
        devices.setCurrentIndex(max(0, devices.findData(self.settings["microphone"])))
        devices.currentIndexChanged.connect(lambda i: self.set_option("microphone", devices.itemData(i)))
        devices.setMinimumWidth(60)
        devices.setSizeAdjustPolicy(W.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        l.addWidget(devices)
        level = box(vertical=False)
        level.addWidget(label("Входной сигнал", "muted"))
        level.addStretch()
        self.views["level_text"] = label("0%", "small")
        level.addWidget(self.views["level_text"])
        l.addLayout(level)
        self.views["meter"] = Meter()
        l.addWidget(self.views["meter"])
        l.addWidget(divider())
        self.slider(l, "Чувствительность", "sensitivity")
        self.slider(l, "Порог уверенности", "confidence")
        l.addWidget(divider())
        self.check(l, "Подавление шума", "noise")
        self.check(l, "Защита от повторов", "repeat")
        return w

    def slider(self, l, text, key):
        row = box(vertical=False)
        row.addWidget(label(text, "muted"))
        row.addStretch()
        value = label(f"{self.settings[key]}%")
        row.addWidget(value)
        l.addLayout(row)
        s = W.QSlider(C.Qt.Horizontal)
        s.setAccessibleName(text)
        s.setRange(0, 100)
        s.setValue(self.settings[key])
        s.valueChanged.connect(lambda v: value.setText(str(v) + "%"))
        s.setTracking(False)
        s.sliderMoved.connect(lambda position: value.setText(f"{position}%"))
        def apply(v):
            if not self.set_option(key, v):
                with C.QSignalBlocker(s):
                    s.setValue(self.settings[key])
                value.setText(f"{s.value()}%")
        s.valueChanged.connect(apply)
        l.addWidget(s)

    def check(self, l, text, key):
        h = box(vertical=False, gap=5)
        h.addWidget(label(text))
        h.addStretch()
        check = W.QCheckBox()
        check.setAccessibleName(text)
        check.setChecked(self.settings[key])

        def change(on):
            if not self.set_option(key, on, key not in ("repeat", "autostart")):
                with C.QSignalBlocker(check):
                    check.setChecked(not on)

        check.toggled.connect(change)
        h.addWidget(check)
        l.addLayout(h)

    def log_panel(self):
        w, l = panel(gap=10, pad=14)
        hdr = heading("Журнал событий", "list-checks")
        hdr.addWidget(button("", lambda: self.navigate(6), "arrow-up-right", "icon"))
        l.addLayout(hdr)
        l.addWidget(divider())
        self.views["recent"] = box(gap=9)
        l.addLayout(self.views["recent"])
        return w

    def fill_log(self):
        recent = self.views.get("recent")
        if recent is not None:
            while recent.count():
                recent.takeAt(0).widget().deleteLater()
            if not self.messages:
                recent.addWidget(label("Событий пока нет", "muted"))
            for clock, title, detail, glyph in list(self.messages)[:3]:
                w = W.QWidget()
                row = box(w, vertical=False, gap=8)
                row.addWidget(
                    symbol(glyph, GREEN if glyph == "circle-check" else ACCENT, 14), alignment=C.Qt.AlignTop
                )
                info = box(gap=2)
                name = label(title, "strong")
                name.setWordWrap(True)
                info.addWidget(name)
                desc = label(clock + "  ·  " + detail, "small")
                desc.setWordWrap(True)
                info.addWidget(desc)
                row.addLayout(info, 1)
                recent.addWidget(w)
        table = self.views.get("history")
        if table is not None:
            table.setRowCount(len(self.messages))
            for i, (clock, title, detail, _) in enumerate(self.messages):
                for j, text in enumerate([clock, title, detail]):
                    table.setItem(i, j, W.QTableWidgetItem(text))

    def history(self):
        w, l = panel()
        l.addLayout(heading("События текущего сеанса", "list-checks"))
        t = W.QTableWidget(0, 3)
        self.views["history"] = t
        t.setHorizontalHeaderLabels(["Время", "Событие", "Подробности"])
        t.horizontalHeader().setSectionResizeMode(1, W.QHeaderView.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        t.verticalHeader().hide()
        t.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        t.setMinimumHeight(340)
        t.setShowGrid(False)
        l.addWidget(t)
        return w

    def clear_log(self):
        self.messages.clear()
        self.events.clear()
        self.last = self.last_sent = None
        self.fill_log()
        self.refresh_last()

    def dashboard(self):
        w, l = panel()
        l.addLayout(heading("Голосовое управление", "audio-lines"))
        for key, title in [
            ("mic", "Состояние микрофона"),
            ("heard", "Последняя фраза"),
            ("sent", "Выполненная команда"),
            ("delay", "Задержка"),
        ]:
            self.value_row(l, key, title)
        l.addWidget(divider())
        l.addWidget(
            button("Открыть профиль героя", lambda: self.navigate(1), "swords"), alignment=C.Qt.AlignLeft
        )
        return w

    def value_row(self, l, key, text):
        row = box(vertical=False)
        row.addWidget(label(text, "muted"))
        row.addStretch()
        out = label("—", "strong")
        out.setWordWrap(True)
        self.views[key] = out
        row.addWidget(out)
        l.addLayout(row)

    def test_page(self, wrap):
        w, l = panel()
        l.addLayout(heading("Проверка голосовой команды", "flask-conical"))
        hint = label(
            "Произнесите фразу из профиля "
            + self.hero["name"]
            + ". В тестовом режиме нажатия клавиш отключены.",
            "muted",
        )
        hint.setWordWrap(True)
        l.addWidget(hint)
        l.addWidget(divider())
        for key, text in [
            ("mic", "Микрофон"),
            ("heard", "Распознанная фраза"),
            ("conf", "Уверенность"),
            ("ability", "Действие"),
            ("key", "Клавиша"),
            ("delay", "Задержка после окончания фразы"),
            ("outcome", "Результат"),
            ("timing", "До решения / ввод этой команды"),
        ]:
            self.value_row(l, key, text)
        wrap.addWidget(w)
        w, l = panel()
        l.addLayout(heading("Обработка сигнала", "audio-lines"))
        self.views["diagnostics"] = label("Ожидание аудиокадров…", "muted")
        self.views["diagnostics"].setWordWrap(True)
        l.addWidget(self.views["diagnostics"])
        self.slider(l, "Чувствительность", "sensitivity")
        self.check(l, "Подавление шума", "noise")
        self.slider(l, "Порог уверенности", "confidence")
        self.check(l, "Защита от повторов", "repeat")
        wrap.addWidget(w)
        w, l = panel()
        l.addLayout(heading("Словарь профиля", "list-checks"))
        dictionary = label(", ".join(self.index) or "Словарь пуст", "muted")
        dictionary.setWordWrap(True)
        l.addWidget(dictionary)
        self.views["missing"] = label("", "muted")
        self.views["missing"].setWordWrap(True)
        l.addWidget(self.views["missing"])
        wrap.addWidget(w)

    def calibration_phrases(self):
        russian = self.settings["language"] == "ru"
        # Prefer distinct abilities so calibration covers several pronunciations.
        groups = {}
        for phrase, action in self.index.items():
            if action.group in ("items", "other") or phrase in self.missing:
                continue
            if any("а" <= c <= "я" or c == "ё" for c in phrase) != russian:
                continue
            groups.setdefault(action.id, []).append(phrase)
        return [words[0] for words in groups.values()] + [
            word for words in groups.values() for word in words[1:]
        ]

    def start_calibration(self):
        if self.calibration is not None or self.emergency or self.closing:
            return
        dialog = CalibrationDialog(self, self.calibration_phrases(), self.settings)
        dialog.sensitivity_preview.connect(
            lambda value: setattr(self.capture, "controls", (value, self.capture.controls[1])))
        self.calibration = dialog
        try:
            self.configure()
            accepted = dialog.exec() == W.QDialog.Accepted
            if accepted and self.calibration is dialog and not self.closing:
                def apply(state):
                    state["before_calibration"] = {key: state["settings"][key] for key in dialog.recommendations}
                    state["settings"].update(dialog.recommendations)
                self.store.commit(apply)
        except (ValueError, OSError) as exc:
            self.error(str(exc))
        finally:
            self.calibration = None
            dialog.deleteLater()
            if not self.closing:
                self.capture.controls = (self.settings["sensitivity"], self.capture.controls[1])
                self.configure()
                self.render()
        if dialog.manual_requested and not self.closing and not self.emergency:
            self.navigate(5)

    def undo_calibration(self):
        def restore(state):
            previous = state.pop("before_calibration", {})
            for key in ("confidence", "sensitivity"):
                if key in previous:
                    state["settings"][key] = previous[key]
        try:
            self.store.commit(restore)
        except (ValueError, OSError) as exc:
            self.error(str(exc))
            return
        self.configure()
        self.render()

    def settings_page(self, wrap):
        top = box(vertical=False, gap=15)
        wrap.addLayout(top)
        top.addWidget(self.audio_panel(), 1, alignment=C.Qt.AlignTop)
        side = box(gap=14)
        top.addLayout(side, 2)
        w, l = panel()
        l.addLayout(heading("Распознавание", "audio-lines"))
        lang = W.QComboBox()
        lang.addItem("Русский · Vosk small RU", "ru")
        lang.addItem("English · Vosk small EN", "en")
        lang.setCurrentIndex(lang.findData(self.settings["language"]))
        lang.setAccessibleName("Язык словаря")
        lang.currentIndexChanged.connect(lambda i: self.set_option("language", lang.itemData(i)))
        l.addWidget(label("Язык словаря", "muted"))
        l.addWidget(lang)
        modes=W.QComboBox()
        for title,value in [("Быстрый","fast"),("Сбалансированный","balanced"),("Точный","precise")]:
            modes.addItem(title,value)
        modes.setCurrentIndex(modes.findData(self.settings["mode"]))
        modes.setAccessibleName("Режим распознавания")
        modes.currentIndexChanged.connect(lambda i:self.set_option("mode",modes.itemData(i)))
        l.addWidget(label("Режим распознавания","muted"))
        l.addWidget(modes)
        calibrate = button("Калибровка микрофона", self.start_calibration)
        self.views["calibrate"] = calibrate
        calibrate.setEnabled(not self.emergency)
        l.addWidget(calibrate)
        if self.store.state.get("before_calibration"):
            l.addWidget(button("Вернуть параметры до калибровки", self.undo_calibration))
        row = box(vertical=False)
        row.addWidget(label("Интервал защиты от повторов", "muted"))
        row.addStretch()
        spin = W.QSpinBox()
        spin.setAccessibleName("Интервал защиты от повторов")
        spin.setRange(100, 5000)
        spin.setSuffix(" мс")
        spin.setValue(self.settings["cooldown"])
        spin.valueChanged.connect(lambda v: self.set_option("cooldown", v, False))
        row.addWidget(spin)
        l.addLayout(row)
        self.views["missing"] = label("", "muted")
        self.views["missing"].setWordWrap(True)
        l.addWidget(self.views["missing"])
        side.addWidget(w)
        w, l = panel()
        l.addLayout(heading("Windows и горячие клавиши", "keyboard"))
        self.check(l, "Запускать вместе с Windows", "autostart")
        for text, shortcut, ident in [
            ("Включение и пауза", "Ctrl + Alt + F8", win.TOGGLE),
            ("Аварийная остановка", "Ctrl + Shift + F12", win.PANIC),
        ]:
            row = box(vertical=False)
            row.addWidget(label(text, "muted"))
            row.addStretch()
            row.addWidget(
                label(
                    shortcut + (" · занято" if win.IS_WIN and ident not in self.hotkeys.registered else ""),
                    "badge",
                )
            )
            l.addLayout(row)
        side.addWidget(w)
        w, l = panel()
        l.addLayout(heading("Каталог и ресурсы", "cpu"))
        l.addWidget(
            label(
                f"{len(self.store.lib.heroes)} героев   ·   Данные патча {self.store.lib.patch}", "strong"
            )
        )
        self.views["resources"] = label("", "muted")
        l.addWidget(self.views["resources"])
        self.views["update_info"] = label(self.update_text, "muted")
        self.views["update_info"].setWordWrap(True)
        l.addWidget(self.views["update_info"])
        self.views["update"] = button("Обновить каталог", self.start_update, "refresh-cw")
        self.views["update"].setEnabled(not self.update_busy)
        l.addWidget(self.views["update"], alignment=C.Qt.AlignLeft)
        l.addWidget(
            button(
                "Руководство пользователя",
                lambda: G.QDesktopServices.openUrl(C.QUrl.fromLocalFile(str(ROOT / "docs/guide.html"))),
                "list-checks",
            ),
            alignment=C.Qt.AlignLeft,
        )
        side.addWidget(w)
        side.addStretch()

    def start_update(self):
        if self.update_busy:
            return
        self.update_busy = True
        self.views["update"].setEnabled(False)
        self.update_progress("Получение списка героев…")

        def job():
            try:
                folder = update_library(DATA / "library", self.signals.progress.emit)
                self.signals.updated.emit(str(folder), "")
            except Exception as exc:
                self.signals.updated.emit("", str(exc))

        threading.Thread(target=job, name="CatalogUpdate", daemon=True).start()

    def update_progress(self, text):
        self.update_text = text
        if "update_info" in self.views:
            self.views["update_info"].setText(text)

    def update_finished(self, folder, error):
        self.update_busy = False
        if folder:
            try:
                lib = Library(folder)
                lib.validate(self.store.state)
                activate_library(DATA / "library", Path(folder))
            except (OSError, KeyError, ValueError, TypeError) as exc:
                error = str(exc)
            else:
                self.store.lib = lib
                self.reindex()
                self.configure()
        self.update_text = "Ошибка обновления · " + error if error else "Каталог обновлён"
        if folder and not error:
            missing = sum(not a.aliases and (not a.passive or bool(a.active_upgrade))
                          for actions in lib.base.values() for a in actions)
            if missing:
                self.update_text += f" · без стандартных фраз: {missing}. Их можно задать в редакторе."
        self.log(self.update_text, "Каталог героев", "refresh-cw")
        self.render()

    def grammar_status(self, serial, missing):
        if serial == self.serial:
            self.missing = missing
            if self.calibration is not None:
                self.calibration.set_phrases(self.calibration_phrases())
            self.refresh_audio()

    def audio_status(self, serial, text):
        if serial != self.serial:
            return
        if text != self.mic_state:
            self.log("Состояние микрофона", text, "mic")
        self.mic_state = text
        if self.calibration is not None and text.startswith("Ожидание микрофона"):
            self.calibration.disconnected(text)
        if text != "Слушает" and "diagnostics" in self.views:
            self.views["diagnostics"].setText(text)
        self.refresh_audio()

    def show_diagnostics(self, serial, snapshot):
        if serial != self.serial:
            return
        if self.calibration is not None:
            self.calibration.observe(snapshot[0], snapshot[12], snapshot[13])
        if "diagnostics" not in self.views:
            return
        (raw, processed, threshold, voiced, sensitivity, noise, mode, language, device, rate,
         short_segments, long_segments) = snapshot[:12]
        def db(value):
            return f"{20 * math.log10(value / 32768):.1f}" if value else "−∞"
        settings = self.routing[4]
        repeat = f"{settings['cooldown']} мс" if settings["repeat"] else "выкл"
        self.views["diagnostics"].setText(
            f"{device} · {rate} Гц → 16000 Гц · {language} · {mode}\n"
            f"Вход {db(raw)} / после фильтра {db(processed)} / порог {db(threshold)} дБFS\n"
            f"Речевой кадр: {'да' if voiced else 'нет'} · чувствительность {sensitivity}% · "
            f"шумоподавление {'вкл' if noise else 'выкл'}\n"
            f"Мин. уверенность {settings['confidence']}% · защита от повторов: {repeat}\n"
            f"Отброшено сегментов: коротких {short_segments}, длинных {long_segments}"
        )

    def audio_level(self, serial, value):
        if serial == self.serial:
            self.level = value
            if "meter" in self.views:
                self.views["meter"].setValue(value)
                self.views["level_text"].setText(str(value) + "%")

    def refresh_audio(self):
        if "calibrate" in self.views:
            self.views["calibrate"].setEnabled(not self.emergency)
        test = self.page == 5
        self.voice.setText(
            ("  Пауза теста" if test else "  Приостановить")
            if self.active
            else ("  Начать тест" if test else "  Включить микрофон")
        )
        self.voice.setObjectName("listening" if self.active else "primary")
        self.voice.setIcon(
            icon("circle-pause" if self.active else "mic", GREEN if self.active else "#281713")
        )
        self.voice.style().unpolish(self.voice)
        self.voice.style().polish(self.voice)
        self.foot_hero.setText(self.hero["name"])
        short = self.mic_state.split(" · ")[0]
        self.foot_mic.setText(short)
        self.foot_mic.setToolTip(self.mic_state)
        self.foot_dictionary.setText(
            f"Словарь: {len(self.index)}   ·   {self.settings['language'].upper()}"
        )
        if "mic" in self.views:
            self.views["mic"].setText(self.mic_state)
        if "missing" in self.views:
            self.views["missing"].setText(
                "Модель не знает: " + ", ".join(self.missing) if self.missing else ""
            )
            self.views["missing"].setVisible(bool(self.missing))
        if "meter" in self.views:
            self.views["meter"].setValue(self.level)
            self.views["level_text"].setText(str(self.level) + "%")

    def recognized(self, serial, text, confidence, ended):
        with self.gate:
            if not self.routing:
                return
            generation,enabled,test,index,settings=self.routing
            if generation != serial or not enabled:
                return
            ev=self.dispatch.evaluate(text,confidence,ended,index,settings,enabled=enabled,test=test)
        self.signals.dispatched.emit(serial,ev)

    def display_event(self,serial,ev):
        if serial!=self.serial:
            return
        if self.calibration is not None:
            if ev.test and ev.status != "Устаревший результат":
                self.calibration.heard(ev.text, ev.confidence)
            return
        test,text,confidence=ev.test,ev.text,ev.confidence
        self.events.appendleft(ev)
        self.last = ev
        if ev.ok and not test:
            self.last_sent = ev
        self.log(
            ev.status,
            f"«{text}» · {ev.action or '—'} · {ev.key or '—'} · {confidence:.0%} · {ev.latency} мс",
            "circle-check" if ev.ok else "circle-x",
        )
        self.refresh_last()

    def refresh_last(self):
        ev = self.last
        if self.page == 5:
            ev = next((e for e in self.events if e.test), None)
        values = dict(
            heard=ev.text if ev else "—",
            sent=(self.last_sent.action + " · " + self.last_sent.key) if self.last_sent else "—",
            delay=f"{ev.latency} мс" if ev else "—",
            timing=(f"{ev.recognition_ms} мс" if ev else "—") + " / " + (
                f"{ev.input_ms:.2f} мс" if ev and ev.input_ms is not None else "не отправлялся"),
            conf=f"{ev.confidence:.0%}" if ev else "—",
            ability=ev.action or "—" if ev else "—",
            key=ev.key or "—" if ev else "—",
            outcome=ev.status if ev else "Ожидание фразы",
        )
        for key, value in values.items():
            if key in self.views:
                self.views[key].setText(value)

    def refresh_stats(self):
        self.game.setText("Dota 2 активна" if win.dota_active() else "Dota 2 не активна")
        now, cpu = time.monotonic(), time.process_time()
        elapsed = now - self.timer_tick[0]
        usage = 100 * (cpu - self.timer_tick[1]) / max(0.001, elapsed)
        self.timer_tick = (now, cpu)
        if "resources" in self.views:
            self.views["resources"].setText(
                f"CPU: {usage:.1f}% ядра    ·    Память: {win.memory_mb():.0f} МБ"
            )

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == C.QEvent.WindowStateChange and self.isMinimized() and self.tray.isVisible():
            C.QTimer.singleShot(0, self.hide)

    def closeEvent(self, event):
        if self.tray.isVisible() and not self.closing:
            event.ignore()
            self.hide()
        else:
            self.shutdown()
            event.accept()

    def shutdown(self):
        if self.calibration is not None:
            self.calibration.reject()
        if self.closing:
            return
        with self.gate:
            self.routing=None
        self.closing = True
        self.poll.stop()
        self.hotkeys.close()
        W.QApplication.instance().removeNativeEventFilter(self.hotkeys)
        self.capture.close()
        self.tray.hide()

    def quit_app(self):
        self.shutdown()
        W.QApplication.quit()
