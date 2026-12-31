"""Lightweight Yunxi humanized startup customization for XGO-Duck AI (v0.3.12+).

Pure Python standard library. All settings and user display names live in
``python/assets/yunxi_custom.json`` — no user names are hardcoded in source.

Replaces the two duck-style ``ConnectionSounds`` cues when enabled:
- ``network`` (Stage 1): gentle waking breath/murmur WAV (never reads stage directions).
- ``voice_service`` (Stage 2): time-of-day personalized waking greeting WAV.
- ``wake`` cue: short response WAV (e.g. "我在。").

``binding_required``, low-battery warnings, and all other system cues remain
untouched. Setting ``enabled=false`` or removing the config/assets restores
stock official duck sounds seamlessly.
"""
from __future__ import annotations

import datetime as _dt
import json
import random
import threading
from pathlib import Path

ASSETS_DIR = Path(__file__).with_name("assets")
CONFIG_PATH = ASSETS_DIR / "yunxi_custom.json"
DEFAULT_WAKE_CUE = ASSETS_DIR / "wake-duck.wav"

_STATE_LOCK = threading.Lock()
_CLAIMED_EVENTS: set[str] = set()
_LAST_PICKED: dict[str, str] = {}


def _is_safe_asset_relpath(name: object) -> bool:
    """Allow safe single filenames or single-subdirectory relative .wav paths."""
    if not isinstance(name, str) or not name or not name.lower().endswith(".wav"):
        return False
    if "\\" in name or name.startswith("/") or ".." in name:
        return False
    parts = Path(name).parts
    return 1 <= len(parts) <= 2 and all(p not in ("", ".", "..") for p in parts)


def load_custom_config(path: Path = CONFIG_PATH) -> dict:
    """Load custom JSON config; return an empty dict on any read/parse error."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def resolve_user_name(cfg: dict) -> str:
    """Return configured preferred/display name, or empty string if unknown."""
    for key in ("preferred_name", "user_display_name"):
        val = cfg.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned:
                return cleaned
    return ""


def format_greeting(template: str, user_name: str) -> str:
    """Render a greeting template with optional ``{name}`` placeholder."""
    return template.replace("{name}", user_name).strip()


def select_time_period(cfg: dict, now: _dt.datetime | None = None) -> str:
    """Return the configured period key matching the local hour (0-23)."""
    hour = (_dt.datetime.now() if now is None else now).hour
    periods = cfg.get("greetings_by_period")
    if not isinstance(periods, dict):
        return ""
    for key, spec in periods.items():
        if not isinstance(spec, dict):
            continue
        start_h = spec.get("start_hour")
        end_h = spec.get("end_hour")
        if not isinstance(start_h, int) or not isinstance(end_h, int):
            continue
        if start_h <= end_h:
            if start_h <= hour <= end_h:
                return key
        else:
            # Wraps past midnight, e.g. 23..4
            if hour >= start_h or hour <= end_h:
                return key
    return next(iter(periods), "")


def _pick_existing_wav(
    candidates: object,
    *,
    assets_dir: Path,
    bucket: str,
    rng: random.Random | None = None,
) -> Path | None:
    if not isinstance(candidates, list):
        return None
    valid: list[tuple[str, Path]] = []
    for item in candidates:
        if not _is_safe_asset_relpath(item):
            continue
        p = assets_dir / item
        if p.is_file():
            valid.append((item, p))
    if not valid:
        return None
    if len(valid) > 1:
        with _STATE_LOCK:
            last = _LAST_PICKED.get(bucket)
        filtered = [entry for entry in valid if entry[0] != last]
        if filtered:
            valid = filtered
    chooser = rng if rng is not None else random
    rel, chosen = chooser.choice(valid)
    with _STATE_LOCK:
        _LAST_PICKED[bucket] = rel
    return chosen


def resolve_wake_cue(
    default_path: Path = DEFAULT_WAKE_CUE,
    *,
    assets_dir: Path = ASSETS_DIR,
    config_path: Path | None = None,
) -> Path:
    """Return custom wake cue WAV path when enabled and present, else ``default_path``."""
    cfg_path = (assets_dir / "yunxi_custom.json") if config_path is None else Path(config_path)
    cfg = load_custom_config(cfg_path)
    if not cfg.get("enabled", False) or not cfg.get("wake_cue_enabled", False):
        return default_path
    name = cfg.get("wake_cue_wav", "")
    if not _is_safe_asset_relpath(name):
        return default_path
    candidate = assets_dir / name
    return candidate if candidate.is_file() else default_path


def resolve_network_cue(
    *,
    assets_dir: Path = ASSETS_DIR,
    config_path: Path | None = None,
    rng: random.Random | None = None,
) -> Path | None:
    """Return Stage-1 waking breath/murmur WAV when enabled and cached, else ``None``."""
    cfg_path = (assets_dir / "yunxi_custom.json") if config_path is None else Path(config_path)
    cfg = load_custom_config(cfg_path)
    if not cfg.get("enabled", False) or not cfg.get("network_cue_enabled", False):
        return None
    stage = cfg.get("network_cues")
    if isinstance(stage, dict):
        return _pick_existing_wav(stage.get("wav_files"), assets_dir=assets_dir, bucket="network", rng=rng)
    return None


def resolve_welcome_wav(
    *,
    assets_dir: Path = ASSETS_DIR,
    config_path: Path | None = None,
    now: _dt.datetime | None = None,
    rng: random.Random | None = None,
) -> Path | None:
    """Return Stage-2 time-of-day personalized waking WAV, else ``None``."""
    cfg_path = (assets_dir / "yunxi_custom.json") if config_path is None else Path(config_path)
    cfg = load_custom_config(cfg_path)
    if not cfg.get("enabled", False) or not cfg.get("welcome_enabled", False):
        return None
    has_name = bool(resolve_user_name(cfg))
    periods = cfg.get("greetings_by_period")
    if isinstance(periods, dict):
        period = select_time_period(cfg, now=now)
        spec = periods.get(period) if period else None
        if isinstance(spec, dict):
            key = "named_wavs" if has_name else "generic_wavs"
            chosen = _pick_existing_wav(
                spec.get(key),
                assets_dir=assets_dir,
                bucket=f"welcome:{period}:{key}",
                rng=rng,
            )
            if chosen is not None:
                return chosen
            # Fallback to generic if named cache hasn't been generated yet
            if has_name:
                chosen = _pick_existing_wav(
                    spec.get("generic_wavs"),
                    assets_dir=assets_dir,
                    bucket=f"welcome:{period}:generic_wavs",
                    rng=rng,
                )
                if chosen is not None:
                    return chosen
    # Legacy single-file fallback
    name = cfg.get("welcome_wav", "")
    if _is_safe_asset_relpath(name):
        candidate = assets_dir / name
        if candidate.is_file():
            return candidate
    return None


def claim_event_once(
    event: str,
    resolver,
    **kwargs,
) -> Path | None:
    """Return custom WAV for ``event`` at most once per process."""
    with _STATE_LOCK:
        if event in _CLAIMED_EVENTS:
            return None
    wav_path = resolver(**kwargs)
    if wav_path is None:
        return None
    with _STATE_LOCK:
        if event in _CLAIMED_EVENTS:
            return None
        _CLAIMED_EVENTS.add(event)
    return wav_path


def claim_network_once(**kwargs) -> Path | None:
    return claim_event_once("network", resolve_network_cue, **kwargs)


def claim_welcome_once(**kwargs) -> Path | None:
    return claim_event_once("voice_service", resolve_welcome_wav, **kwargs)


def reset_event_latches() -> None:
    """Reset one-time latches and last-picked state (for unit tests only)."""
    with _STATE_LOCK:
        _CLAIMED_EVENTS.clear()
        _LAST_PICKED.clear()
