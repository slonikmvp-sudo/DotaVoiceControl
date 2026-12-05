import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from dvc.core import (
    ROOT,
    DEFAULTS,
    Library,
    Store,
    Dispatcher,
    default_state,
    index_actions,
    normalize,
    phrases,
)


class Profiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = Library(ROOT / "assets/catalog")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.lib, Path(self.temp.name) / "settings.json")

    def test_all_heroes_and_local_art(self):
        self.assertGreaterEqual(len(self.lib.heroes), 126)
        self.assertNotIn("invoker", self.lib.heroes)
        for h in self.lib.heroes.values():
            self.assertTrue((self.lib.directory / h["portrait"]).is_file())
            self.assertTrue(h["actions"])
            for a in h["actions"]:
                self.assertTrue((self.lib.directory / a["icon"]).is_file(), a["id"])
        self.lib.validate(default_state())

    def test_normalization_and_whole_utterance(self):
        self.assertEqual(phrases(" Хук, ХУК,   тЁмный   крюк , ,"), ["хук", "темный крюк"])

        def edit(s):
            s["profiles"]["pudge"] = {"pudge_meat_hook": {"aliases": "хук, кинь крюк"}}

        self.store.commit(edit)
        index = index_actions(self.lib.actions(self.store.state))
        self.assertEqual(index[normalize(" КИНЬ  КРЮК")].id, index["хук"].id)
        self.assertNotIn("крюк", index)
        self.assertNotIn("суперхук", index)

    def test_conflict_is_atomic(self):
        self.store.commit(lambda s: s.update(hero="pudge"))
        saved = self.store.path.read_bytes()

        def edit(s):
            s["profiles"]["pudge"] = {"pudge_rot": {"aliases": "  ХУК "}}

        with self.assertRaisesRegex(ValueError, "Meat Hook"):
            self.store.commit(edit)
        self.assertEqual(self.store.path.read_bytes(), saved)
        self.assertFalse(self.store.state["profiles"])

    def test_global_conflict_with_inactive_hero(self):
        self.store.commit(lambda s: s.update(hero="axe"))
        with self.assertRaisesRegex(ValueError, "Pudge"):
            self.store.commit(lambda s: s["common"].update(stop={"aliases": "дизмембер"}), True)

    def test_switch_hero_and_persist_common(self):
        self.store.commit(lambda s: s["common"].update(neutral={"key": "F6", "aliases": "амулет"}), True)
        self.assertIn("хук", index_actions(self.lib.actions(self.store.state)))
        self.store.commit(lambda s: s.update(hero="axe"))
        restored = Store(self.lib, self.store.path)
        index = index_actions(self.lib.actions(restored.state))
        self.assertNotIn("хук", index)
        self.assertEqual(index["амулет"].key, "F6")

    def test_import_and_export(self):
        self.store.commit(
            lambda s: s["profiles"].update(
                pudge={"user_test": dict(name="Своя команда", key="G", aliases="глянь", group="extra")}
            )
        )
        path = Path(self.temp.name) / "p.json"
        self.store.export_profile(path)
        self.store.commit(lambda s: s.update(hero="axe", profiles={}))
        self.store.import_profile(path)
        self.assertEqual(self.store.state["hero"], "pudge")
        self.assertEqual(index_actions(self.lib.actions(self.store.state))["глянь"].key, "G")

    def test_bad_import_and_disk_error_preserve_settings(self):
        path = Path(self.temp.name) / "bad.json"
        path.write_text(
            json.dumps(
                dict(
                    format="dvc-profile", version=1, hero="pudge", actions={"user_test": {"group": "other"}}
                )
            )
        )
        with self.assertRaises(ValueError):
            self.store.import_profile(path)
        with patch("dvc.core.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.commit(lambda s: s.update(hero="axe"))
        self.assertEqual(self.store.state, default_state())

    def test_same_phrase_allowed_in_different_profiles(self):
        self.store.commit(lambda s: s["profiles"].update(axe={"axe_berserkers_call": {"aliases": "хук"}}))
        self.lib.validate(self.store.state)


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.now = 10.0
        self.foreground = True
        self.dispatch = Dispatcher(self.sent.append, lambda: self.foreground, lambda: self.now)
        self.index = index_actions(Library(ROOT / "assets/catalog").actions(default_state()))
        self.settings = DEFAULTS.copy()

    def hear(self, phrase="крюк", confidence=0.9, enabled=True, test=False):
        return self.dispatch.evaluate(
            phrase, confidence, self.now - 0.45, self.index, self.settings, enabled=enabled, test=test
        )

    def test_one_phrase_one_press(self):
        e = self.hear()
        self.assertTrue(e.ok)
        self.assertEqual(e.latency, 450)
        self.assertEqual(self.sent, ["Q"])
        self.assertEqual(self.hear("хук").status, "Повтор команды")
        self.now += 1
        self.assertTrue(self.hear("хук").ok)
        self.assertEqual(self.sent, ["Q", "Q"])

    def test_focus_confidence_pause(self):
        self.foreground = False
        self.assertFalse(self.hear().ok)
        self.assertFalse(self.hear(confidence=0.4).ok)
        self.assertFalse(self.hear(confidence=float("nan")).ok)
        self.assertFalse(self.hear(enabled=False).ok)
        self.assertFalse(self.hear("скажи хук").ok)
        self.assertEqual(self.sent, [])

    def test_dry_run_never_calls_input_or_foreground(self):
        self.dispatch.foreground = lambda: self.fail("foreground check in test")
        e = self.hear(test=True)
        self.assertTrue(e.test and e.ok)
        self.assertEqual((e.action, e.key), ("Meat Hook", "Q"))
        self.assertEqual(self.sent, [])

    def test_failed_send_does_not_start_cooldown(self):
        def fail(key):
            raise OSError("Нет фокуса")

        self.dispatch.send = fail
        self.assertFalse(self.hear().ok)
        self.dispatch.send = self.sent.append
        self.assertTrue(self.hear().ok)

    def test_confidence_and_repeat_boundaries(self):
        for threshold in (0, 50, 100):
            self.settings.update(confidence=threshold, repeat=False)
            self.assertTrue(self.hear(confidence=threshold / 100).ok)
            if threshold:
                self.assertFalse(self.hear(confidence=(threshold - 1) / 100).ok)
        self.settings.update(confidence=80, repeat=True)
        for interval in (100, 2550, 5000):
            self.settings["cooldown"] = interval
            self.dispatch.recent.clear()
            self.assertTrue(self.hear().ok)
            self.now += (interval - 2) / 1000
            self.assertFalse(self.hear().ok)
            self.assertTrue(self.hear("гниль").ok)
            self.now += .004
            self.assertTrue(self.hear().ok)
