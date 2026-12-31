"""Unit tests for the humanized Yunxi startup customization helper."""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parent.parent / "python"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

import yunxi_custom  # noqa: E402


class TestYunxiCustom(unittest.TestCase):
    def setUp(self) -> None:
        yunxi_custom.reset_event_latches()

    def tearDown(self) -> None:
        yunxi_custom.reset_event_latches()

    def test_real_repo_assets_and_config_resolve(self) -> None:
        wake = yunxi_custom.resolve_wake_cue(yunxi_custom.DEFAULT_WAKE_CUE)
        net = yunxi_custom.resolve_network_cue()
        self.assertEqual(wake.name, "wake-yunxi.wav")
        self.assertTrue(wake.is_file())
        self.assertIsNotNone(net)
        self.assertTrue(net.is_file())
        for hour, expected_prefix in (
            (6, "greet-early-morning-generic"),
            (10, "greet-morning-generic"),
            (14, "greet-afternoon-generic"),
            (20, "greet-evening-generic"),
            (1, "greet-late-night-generic"),
        ):
            chosen = yunxi_custom.resolve_welcome_wav(now=dt.datetime(2026, 12, 31, hour, 0))
            self.assertIsNotNone(chosen, f"missing greeting wav for hour={hour}")
            self.assertTrue(chosen.name.startswith(expected_prefix), f"hour={hour} got {chosen.name}")
            self.assertTrue(chosen.is_file())

    def test_name_free_fallback_when_user_name_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp)
            sub = assets / "yunxi"
            sub.mkdir()
            generic = sub / "greet-morning-generic-01.wav"
            generic.write_bytes(b"RIFF")
            (assets / "yunxi_custom.json").write_text(
                json.dumps(
                    {
                        "enabled": True,
                        "preferred_name": "",
                        "user_display_name": "",
                        "welcome_enabled": True,
                        "greetings_by_period": {
                            "morning": {
                                "start_hour": 0,
                                "end_hour": 23,
                                "named_wavs": ["yunxi/greet-morning-named-01.wav"],
                                "generic_wavs": ["yunxi/greet-morning-generic-01.wav"],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            chosen = yunxi_custom.resolve_welcome_wav(assets_dir=assets)
            self.assertEqual(chosen, generic)

    def test_disabled_or_missing_config_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp)
            default = assets / "wake-duck.wav"
            default.write_bytes(b"default")
            self.assertEqual(yunxi_custom.resolve_wake_cue(default, assets_dir=assets), default)
            self.assertIsNone(yunxi_custom.resolve_network_cue(assets_dir=assets))
            self.assertIsNone(yunxi_custom.resolve_welcome_wav(assets_dir=assets))
            (assets / "yunxi_custom.json").write_text(
                json.dumps({"enabled": False, "network_cue_enabled": True, "welcome_enabled": True, "wake_cue_enabled": True}),
                encoding="utf-8",
            )
            self.assertEqual(yunxi_custom.resolve_wake_cue(default, assets_dir=assets), default)
            self.assertIsNone(yunxi_custom.resolve_network_cue(assets_dir=assets))
            self.assertIsNone(yunxi_custom.resolve_welcome_wav(assets_dir=assets))

    def test_path_traversal_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp)
            default = assets / "wake-duck.wav"
            default.write_bytes(b"default")
            (assets / "yunxi_custom.json").write_text(
                json.dumps(
                    {
                        "enabled": True,
                        "wake_cue_enabled": True,
                        "wake_cue_wav": "../escape.wav",
                        "network_cue_enabled": True,
                        "network_cues": {"wav_files": ["a/b/c.wav", "/etc/passwd.wav"]},
                        "welcome_enabled": True,
                        "welcome_wav": "/etc/passwd.wav",
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(yunxi_custom.resolve_wake_cue(default, assets_dir=assets), default)
            self.assertIsNone(yunxi_custom.resolve_network_cue(assets_dir=assets))
            self.assertIsNone(yunxi_custom.resolve_welcome_wav(assets_dir=assets))

    def test_events_claimed_at_most_once_per_process(self) -> None:
        self.assertIsNotNone(yunxi_custom.claim_network_once())
        self.assertIsNone(yunxi_custom.claim_network_once())
        self.assertIsNotNone(yunxi_custom.claim_welcome_once())
        self.assertIsNone(yunxi_custom.claim_welcome_once())


if __name__ == "__main__":
    unittest.main()
