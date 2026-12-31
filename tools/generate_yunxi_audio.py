#!/usr/bin/env python3
"""Pre-generate local Yunxi waking & greeting WAV cache via OpenAI-compatible TTS (oMLX).

Reads settings from ``python/assets/yunxi_custom.json`` and credentials from
environment variables only (zero hardcoded keys or machine paths):
- ``XGODUCK_TTS_BASE_URL`` (fallback: ``XGODUCK_LLM_BASE_URL`` / ``http://127.0.0.1:8000/v1``)
- ``XGODUCK_TTS_API_KEY``  (fallback: ``XGODUCK_LLM_API_KEY``)
- ``XGODUCK_TTS_MODEL``    (default: ``Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit``)
"""
from __future__ import annotations

import array
import io
import json
import os
import sys
import urllib.request
import wave
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "python" / "assets"
CONFIG_PATH = ASSETS_DIR / "yunxi_custom.json"

sys.path.insert(0, str(REPO_ROOT / "python"))
from yunxi_custom import format_greeting, resolve_user_name  # noqa: E402


def resample_pcm16_mono(wav_bytes: bytes, target_rate_hz: int = 16000) -> tuple[bytes, float]:
    """Convert 16-bit PCM WAV bytes to mono PCM16 at ``target_rate_hz`` (pure stdlib)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        channels = w.getnchannels()
        width = w.getsampwidth()
        src_rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got sample width {width}")
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if channels > 1:
        mono = array.array("h")
        for i in range(0, len(samples) - channels + 1, channels):
            mono.append(max(-32768, min(32767, sum(samples[i : i + channels]) // channels)))
        samples = mono
    if src_rate != target_rate_hz and len(samples) > 1:
        out_len = max(1, int(round(len(samples) * target_rate_hz / src_rate)))
        ratio = (len(samples) - 1) / max(1, out_len - 1)
        out = array.array("h")
        for i in range(out_len):
            pos = i * ratio
            idx = int(pos)
            frac = pos - idx
            s0 = samples[idx]
            s1 = samples[min(idx + 1, len(samples) - 1)]
            out.append(max(-32768, min(32767, int(round(s0 + (s1 - s0) * frac)))))
        samples = out
    buf = io.BytesIO()
    with wave.open(buf, "wb") as ow:
        ow.setnchannels(1)
        ow.setsampwidth(2)
        ow.setframerate(target_rate_hz)
        out_arr = array.array("h", samples)
        if sys.byteorder != "little":
            out_arr.byteswap()
        ow.writeframes(out_arr.tobytes())
    return buf.getvalue(), round(len(samples) / target_rate_hz, 3)


def synthesize_wav(
    base_url: str,
    api_key: str,
    model: str,
    text: str,
    voice: str,
    speed: float,
    instructions: str = "",
) -> bytes:
    url = base_url.rstrip("/") + "/audio/speech"
    body: dict[str, object] = {
        "model": model,
        "input": text,
        "voice": voice,
        "speed": speed,
        "response_format": "wav",
    }
    if instructions:
        body["instructions"] = instructions
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30.0) as resp:
        return resp.read()


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    base_url = (
        os.environ.get("XGODUCK_TTS_BASE_URL")
        or os.environ.get("XGODUCK_LLM_BASE_URL")
        or "http://127.0.0.1:8000/v1"
    )
    api_key = (
        os.environ.get("XGODUCK_TTS_API_KEY")
        or os.environ.get("XGODUCK_LLM_API_KEY")
        or ""
    )
    model = os.environ.get("XGODUCK_TTS_MODEL", "Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit")
    voice = str(cfg.get("tts_voice", "vivian"))
    target_rate = int(cfg.get("audio_format", {}).get("sample_rate_hz", 16000))
    user_name = resolve_user_name(cfg)

    jobs: list[tuple[str, str, float, str]] = []

    # Stage 1: network waking breath / murmur cues
    net = cfg.get("network_cues") or {}
    net_texts = net.get("candidates") or []
    net_wavs = net.get("wav_files") or []
    for text, rel in zip(net_texts, net_wavs):
        jobs.append((rel, text, float(net.get("speed", 0.85)), str(net.get("instructions", ""))))

    # Stage 2: time-of-day personalized & generic waking greetings
    w_speed = float(cfg.get("welcome_speed", 0.92))
    w_inst = str(cfg.get("welcome_instructions", ""))
    for _period, spec in (cfg.get("greetings_by_period") or {}).items():
        if user_name:
            for tmpl, rel in zip(spec.get("named_texts") or [], spec.get("named_wavs") or []):
                jobs.append((rel, format_greeting(tmpl, user_name), w_speed, w_inst))
        for text, rel in zip(spec.get("generic_texts") or [], spec.get("generic_wavs") or []):
            jobs.append((rel, text, w_speed, w_inst))

    # Wake word ack cue
    if cfg.get("wake_cue_wav") and cfg.get("wake_cue_text"):
        jobs.append((cfg["wake_cue_wav"], cfg["wake_cue_text"], float(cfg.get("tts_speed", 0.95)), w_inst))

    results = []
    for rel, text, speed, inst in jobs:
        out_path = ASSETS_DIR / rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw = synthesize_wav(base_url, api_key, model, text, voice, speed, inst)
        wav16, dur_s = resample_pcm16_mono(raw, target_rate_hz=target_rate)
        out_path.write_bytes(wav16)
        results.append(
            {
                "file": str(out_path.relative_to(REPO_ROOT)),
                "text": text,
                "duration_s": dur_s,
                "bytes": len(wav16),
            }
        )

    print(json.dumps({"status": "ok", "voice": voice, "count": len(results), "generated": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
