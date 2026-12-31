#!/usr/bin/env python3
"""Hardware-free transition tests for tb-tray's wedge recovery."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("TB_TRAY_PATH", str(ROOT / "tb-tray")))


def load_tray_module():
    """Import the script with GI stubbed; no display or hardware is needed."""
    gi = types.ModuleType("gi")
    gi.require_version = lambda *_: None
    repository = types.ModuleType("gi.repository")
    repository.AyatanaAppIndicator3 = types.ModuleType(
        "gi.repository.AyatanaAppIndicator3")
    repository.GLib = types.ModuleType("gi.repository.GLib")
    repository.Gtk = types.ModuleType("gi.repository.Gtk")
    repository.Gio = types.ModuleType("gi.repository.Gio")
    gi.repository = repository
    stubs = {
        "gi": gi,
        "gi.repository": repository,
        "gi.repository.AyatanaAppIndicator3":
            repository.AyatanaAppIndicator3,
        "gi.repository.GLib": repository.GLib,
        "gi.repository.Gtk": repository.Gtk,
        "gi.repository.Gio": repository.Gio,
    }
    with mock.patch.dict(sys.modules, stubs):
        loader = importlib.machinery.SourceFileLoader(
            "tb_tray_under_test", str(SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
    return module


class ImmediateThread:
    """Run transition workers synchronously so assertions are deterministic."""

    def __init__(self, target, args=(), daemon=None, **kwargs):
        self.target = target
        self.args = args

    def start(self):
        self.target(*self.args)


class WedgeRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = load_tray_module()

    def make_tray(self, *, stream, prev="WEDGED", cooldown=False,
                  own_reset=False, hotplug=False):
        module = self.module
        tray = module.Tray.__new__(module.Tray)
        now = module.time.monotonic()
        tray.prev_state = prev
        tray.wedge_since = now - 902 if prev == "WEDGED" else None
        tray.wedge_toasted = False
        tray.last_auto_kick = (now if cooldown else
                               now - module.KICK_COOLDOWN - 1)
        tray._self_reset_at = now if own_reset else None
        tray._hotplug_armed = hotplug
        tray._hotplug_pending = hotplug
        tray.kicks = []
        tray.toasts = []
        tray.relinks = []
        tray.hotplug_heals = []
        tray.tb_stream_active = lambda: stream
        tray.kick_audio = lambda reason: tray.kicks.append(reason)
        tray._toast = lambda *args, **kwargs: tray.toasts.append((args, kwargs))
        tray._relink_heal = lambda st: tray.relinks.append(st)
        tray._hotplug_heal = lambda st: tray.hotplug_heals.append(st)
        return tray

    def transition(self, tray, *, state="LINKED", default=True):
        st = {"state": state, "battery": 82, "sink_default": default}
        fake_threading = types.SimpleNamespace(Thread=ImmediateThread)
        with mock.patch.object(self.module, "threading", fake_threading):
            with contextlib.redirect_stdout(io.StringIO()):
                tray.state_changed(st)
        return st

    def test_idle_selected_sink_is_kicked_before_next_call_stream(self):
        tray = self.make_tray(stream=False)
        self.transition(tray, default=True)
        self.assertEqual(tray.kicks, ["transmitter flap cleared"])
        self.assertEqual(len(tray.toasts), 1)

    def test_idle_unselected_sink_is_left_alone(self):
        tray = self.make_tray(stream=False)
        self.transition(tray, default=False)
        self.assertEqual(tray.kicks, [])
        self.assertEqual(tray.toasts, [])

    def test_live_stream_is_still_kicked_when_not_default(self):
        tray = self.make_tray(stream=True)
        self.transition(tray, default=False)
        self.assertEqual(tray.kicks, ["transmitter flap cleared"])

    def test_cooldown_still_suppresses_idle_selected_kick(self):
        tray = self.make_tray(stream=False, cooldown=True)
        self.transition(tray, default=True)
        self.assertEqual(tray.kicks, [])

    def test_own_reset_guard_still_suppresses_idle_selected_kick(self):
        tray = self.make_tray(stream=False, own_reset=True)
        self.transition(tray, default=True)
        self.assertEqual(tray.kicks, [])

    def test_missing_default_field_preserves_stream_based_behavior(self):
        for stream, expected in ((False, 0), (True, 1)):
            with self.subTest(stream=stream):
                tray = self.make_tray(stream=stream)
                self.transition(tray, default=None)
                self.assertEqual(len(tray.kicks), expected)

    def test_hotplug_recovery_does_not_double_kick(self):
        tray = self.make_tray(stream=False, hotplug=True)
        self.transition(tray, default=True)
        self.assertEqual(len(tray.hotplug_heals), 1)
        self.assertEqual(tray.kicks, [])

    def test_unlinked_relink_path_is_unchanged(self):
        tray = self.make_tray(stream=False, prev="UNLINKED")
        st = self.transition(tray, default=True)
        self.assertEqual(tray.relinks, [st])
        self.assertEqual(tray.kicks, [])


if __name__ == "__main__":
    unittest.main()
