#!/usr/bin/env python3
"""Reproducible DSP post-processor for Yunxi startup WAV assets (TASK15.2).

Pure Python standard library (zero third-party dependencies).
Reads V1 WAV files read-only and writes V2 optimized WAV files to a separate
audition directory without modifying or overwriting any V1 source asset.

Output format guarantee for every file:
- WAV (RIFF PCM)
- 16-bit signed little-endian PCM
- 16000 Hz
- Mono (1 channel)

Processing stages:
1. DC offset removal
2. Gentle 2nd-order Butterworth high-pass filter (140 Hz) to remove rumble
   and protect small robot speaker excursion
3. Gentle peaking EQ presence boost (2800 Hz, +2.2 dB, Q=1.1) for small-
   speaker vocal intelligibility without harshness
4. Leading / trailing silence trimming with natural breathing margins
5. Unnatural internal pause compression with cosine crossfade splicing
6. Smooth cosine fade-in / fade-out to eliminate abrupt attack/release clicks
7. Active-RMS loudness normalization tailored by cue role (intimate Stage-1
   wake breath vs clear Stage-2 greeting vs softer late-night cue)
8. Soft-knee peak limiter (ceiling -1.5 dBFS) to prevent clipping/pops
"""
from __future__ import annotations

import argparse
import array
import json
import math
import shutil
import sys
import wave
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC_DIR = REPO_ROOT / "python" / "assets" / "yunxi"
DEFAULT_OUT_DIR = DEFAULT_SRC_DIR / "audition" / "task15_2"

SAMPLE_RATE_HZ = 16000
CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2
SILENCE_THRESH_DB = -42.0
FRAME_MS = 10


@dataclass(frozen=True)
class ClipProfile:
    role: str
    target_active_rms_db: float
    lead_pad_ms: int
    trail_pad_ms: int
    max_pause_ms: int
    fade_in_ms: int
    fade_out_ms: int
    hp_cutoff_hz: float
    presence_freq_hz: float
    presence_gain_db: float
    presence_q: float
    limiter_ceiling_db: float = -1.5
    crossfade_ms: int = 18


PROFILES: dict[str, ClipProfile] = {
    "wake-breath-01.wav": ClipProfile(
        role="stage1_wake_breath",
        target_active_rms_db=-20.5,
        lead_pad_ms=45,
        trail_pad_ms=140,
        max_pause_ms=160,
        fade_in_ms=35,
        fade_out_ms=75,
        hp_cutoff_hz=120.0,
        presence_freq_hz=2600.0,
        presence_gain_db=1.6,
        presence_q=1.0,
    ),
    "wake-breath-02.wav": ClipProfile(
        role="stage1_wake_breath",
        target_active_rms_db=-20.5,
        lead_pad_ms=45,
        trail_pad_ms=140,
        max_pause_ms=160,
        fade_in_ms=35,
        fade_out_ms=75,
        hp_cutoff_hz=120.0,
        presence_freq_hz=2600.0,
        presence_gain_db=1.6,
        presence_q=1.0,
    ),
    "greet-early-morning-generic-01.wav": ClipProfile(
        role="stage2_greeting",
        target_active_rms_db=-18.0,
        lead_pad_ms=50,
        trail_pad_ms=160,
        max_pause_ms=180,
        fade_in_ms=18,
        fade_out_ms=55,
        hp_cutoff_hz=140.0,
        presence_freq_hz=2800.0,
        presence_gain_db=2.2,
        presence_q=1.1,
    ),
    "greet-morning-generic-01.wav": ClipProfile(
        role="stage2_greeting",
        target_active_rms_db=-18.0,
        lead_pad_ms=50,
        trail_pad_ms=160,
        max_pause_ms=180,
        fade_in_ms=18,
        fade_out_ms=55,
        hp_cutoff_hz=140.0,
        presence_freq_hz=2800.0,
        presence_gain_db=2.4,
        presence_q=1.1,
    ),
    "greet-afternoon-generic-01.wav": ClipProfile(
        role="stage2_greeting",
        target_active_rms_db=-18.0,
        lead_pad_ms=50,
        trail_pad_ms=160,
        max_pause_ms=180,
        fade_in_ms=18,
        fade_out_ms=55,
        hp_cutoff_hz=140.0,
        presence_freq_hz=2800.0,
        presence_gain_db=2.2,
        presence_q=1.1,
    ),
    "greet-evening-generic-01.wav": ClipProfile(
        role="stage2_greeting",
        target_active_rms_db=-18.0,
        lead_pad_ms=50,
        trail_pad_ms=160,
        max_pause_ms=180,
        fade_in_ms=18,
        fade_out_ms=55,
        hp_cutoff_hz=140.0,
        presence_freq_hz=2800.0,
        presence_gain_db=2.2,
        presence_q=1.1,
    ),
    "greet-late-night-generic-01.wav": ClipProfile(
        role="stage2_greeting_soft",
        target_active_rms_db=-19.5,
        lead_pad_ms=55,
        trail_pad_ms=180,
        max_pause_ms=260,
        fade_in_ms=24,
        fade_out_ms=65,
        hp_cutoff_hz=130.0,
        presence_freq_hz=2600.0,
        presence_gain_db=1.6,
        presence_q=1.0,
    ),
}

TARGET_FILES = tuple(PROFILES.keys())


def db_to_lin(db: float) -> float:
    return 10.0 ** (db / 20.0)


def lin_to_db(val: float) -> float:
    return 20.0 * math.log10(max(val, 1e-12))


def read_wav_mono_f64(path: Path) -> tuple[list[float], int, int, int]:
    with wave.open(str(path), "rb") as w:
        ch = w.getnchannels()
        sw = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError(f"{path}: expected 16-bit PCM, got {sw * 8}-bit")
    arr = array.array("h")
    arr.frombytes(raw)
    if sys.byteorder != "little":
        arr.byteswap()
    if ch == 1:
        samples = [x / 32768.0 for x in arr]
    else:
        samples = []
        for i in range(0, len(arr) - ch + 1, ch):
            samples.append(sum(arr[i : i + ch]) / (ch * 32768.0))
    return samples, sr, ch, sw


def write_wav_pcm16_mono(path: Path, samples: list[float], sample_rate_hz: int = SAMPLE_RATE_HZ) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h")
    for x in samples:
        clamped = max(-1.0, min(32767.0 / 32768.0, x))
        pcm.append(int(round(clamped * 32768.0)))
    if sys.byteorder != "little":
        pcm.byteswap()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(CHANNELS)
        w.setsampwidth(SAMPLE_WIDTH_BYTES)
        w.setframerate(sample_rate_hz)
        w.writeframes(pcm.tobytes())


def apply_biquad(samples: list[float], b0: float, b1: float, b2: float, a0: float, a1: float, a2: float) -> list[float]:
    nb0, nb1, nb2 = b0 / a0, b1 / a0, b2 / a0
    na1, na2 = a1 / a0, a2 / a0
    x1 = x2 = y1 = y2 = 0.0
    out: list[float] = []
    for x0 in samples:
        y0 = nb0 * x0 + nb1 * x1 + nb2 * x2 - na1 * y1 - na2 * y2
        out.append(y0)
        x2, x1 = x1, x0
        y2, y1 = y1, y0
    return out


def highpass_filter(samples: list[float], sr: int, cutoff_hz: float, q: float = 0.7071) -> list[float]:
    omega = 2.0 * math.pi * cutoff_hz / sr
    cos_w = math.cos(omega)
    alpha = math.sin(omega) / (2.0 * q)
    b0 = (1.0 + cos_w) / 2.0
    b1 = -(1.0 + cos_w)
    b2 = (1.0 + cos_w) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w
    a2 = 1.0 - alpha
    return apply_biquad(samples, b0, b1, b2, a0, a1, a2)


def peaking_eq(samples: list[float], sr: int, freq_hz: float, gain_db: float, q: float) -> list[float]:
    if abs(gain_db) < 1e-6:
        return list(samples)
    amp = 10.0 ** (gain_db / 40.0)
    omega = 2.0 * math.pi * freq_hz / sr
    cos_w = math.cos(omega)
    alpha = math.sin(omega) / (2.0 * q)
    b0 = 1.0 + alpha * amp
    b1 = -2.0 * cos_w
    b2 = 1.0 - alpha * amp
    a0 = 1.0 + alpha / amp
    a1 = -2.0 * cos_w
    a2 = 1.0 - alpha / amp
    return apply_biquad(samples, b0, b1, b2, a0, a1, a2)


def frame_rms_list(samples: list[float], sr: int, frame_ms: int = FRAME_MS) -> tuple[list[float], int]:
    hop = max(1, sr * frame_ms // 1000)
    rms: list[float] = []
    for i in range(0, len(samples), hop):
        seg = samples[i : i + hop]
        if not seg:
            break
        rms.append(math.sqrt(sum(x * x for x in seg) / len(seg)))
    return rms, hop


def analyze_samples(samples: list[float], sr: int) -> dict[str, object]:
    if not samples:
        return {"duration_s": 0.0, "samples": 0}
    mean = sum(samples) / len(samples)
    peak = max(abs(x) for x in samples)
    clips = sum(1 for x in samples if abs(x) >= 32760 / 32768.0)
    rms = math.sqrt(sum(x * x for x in samples) / len(samples))
    frms, _ = frame_rms_list(samples, sr, FRAME_MS)
    thresh = db_to_lin(SILENCE_THRESH_DB)
    active = [i for i, r in enumerate(frms) if r > thresh]
    lead_ms = active[0] * FRAME_MS if active else len(frms) * FRAME_MS
    trail_ms = (len(frms) - 1 - active[-1]) * FRAME_MS if active else 0
    active_rms = math.sqrt(sum(frms[i] ** 2 for i in active) / max(1, len(active))) if active else 0.0

    pauses: list[dict[str, int]] = []
    if active:
        i = active[0]
        end = active[-1]
        in_p = False
        ps = 0
        while i <= end:
            if frms[i] <= thresh:
                if not in_p:
                    in_p = True
                    ps = i
            else:
                if in_p:
                    dur_ms = (i - ps) * FRAME_MS
                    if dur_ms >= 80:
                        pauses.append({"start_ms": ps * FRAME_MS, "end_ms": i * FRAME_MS, "duration_ms": dur_ms})
                    in_p = False
            i += 1

    return {
        "duration_s": round(len(samples) / sr, 3),
        "samples": len(samples),
        "dc_offset": round(mean, 6),
        "peak_dbfs": round(lin_to_db(peak), 2),
        "rms_dbfs": round(lin_to_db(rms), 2),
        "active_rms_dbfs": round(lin_to_db(active_rms), 2),
        "clipped_samples": clips,
        "lead_silence_ms": lead_ms,
        "trail_silence_ms": trail_ms,
        "internal_pauses_ge_80ms": pauses,
    }


def trim_outer_silence(samples: list[float], sr: int, lead_pad_ms: int, trail_pad_ms: int) -> list[float]:
    frms, hop = frame_rms_list(samples, sr, FRAME_MS)
    thresh = db_to_lin(SILENCE_THRESH_DB)
    active = [i for i, r in enumerate(frms) if r > thresh]
    if not active:
        return list(samples)
    lead_pad_samples = sr * lead_pad_ms // 1000
    trail_pad_samples = sr * trail_pad_ms // 1000
    start = max(0, active[0] * hop - lead_pad_samples)
    end = min(len(samples), (active[-1] + 1) * hop + trail_pad_samples)
    return samples[start:end]


def compress_internal_pauses(samples: list[float], sr: int, max_pause_ms: int, crossfade_ms: int) -> list[float]:
    frms, hop = frame_rms_list(samples, sr, FRAME_MS)
    thresh = db_to_lin(SILENCE_THRESH_DB)
    active = [i for i, r in enumerate(frms) if r > thresh]
    if not active:
        return list(samples)

    max_frames = max(1, max_pause_ms // FRAME_MS)
    xfade_samples = max(1, sr * crossfade_ms // 1000)

    # Identify internal quiet segments to shorten
    cut_ranges: list[tuple[int, int]] = []
    i = active[0]
    end = active[-1]
    while i <= end:
        if frms[i] <= thresh:
            ps = i
            while i <= end and frms[i] <= thresh:
                i += 1
            dur_frames = i - ps
            if dur_frames > max_frames:
                keep_left = max_frames // 2
                keep_right = max_frames - keep_left
                cut_start = (ps + keep_left) * hop
                cut_end = (i - keep_right) * hop
                if cut_end > cut_start + xfade_samples:
                    cut_ranges.append((cut_start, cut_end))
        else:
            i += 1

    if not cut_ranges:
        return list(samples)

    out: list[float] = []
    cursor = 0
    for cut_start, cut_end in cut_ranges:
        out.extend(samples[cursor:cut_start])
        # Cosine crossfade across splice boundary to avoid any click
        xf = min(xfade_samples, len(out), len(samples) - cut_end)
        if xf > 1:
            tail = out[-xf:]
            head = samples[cut_end : cut_end + xf]
            blended = []
            for k in range(xf):
                t = 0.5 - 0.5 * math.cos(math.pi * k / (xf - 1))
                blended.append(tail[k] * (1.0 - t) + head[k] * t)
            out[-xf:] = blended
            cursor = cut_end + xf
        else:
            cursor = cut_end
    out.extend(samples[cursor:])
    return out


def apply_fades(samples: list[float], sr: int, fade_in_ms: int, fade_out_ms: int) -> list[float]:
    out = list(samples)
    n = len(out)
    fi = min(n, sr * fade_in_ms // 1000)
    fo = min(n, sr * fade_out_ms // 1000)
    for k in range(fi):
        gain = 0.5 - 0.5 * math.cos(math.pi * k / max(1, fi - 1))
        out[k] *= gain
    for k in range(fo):
        gain = 0.5 - 0.5 * math.cos(math.pi * k / max(1, fo - 1))
        out[n - 1 - k] *= gain
    return out


def soft_limit(samples: list[float], ceiling_db: float) -> list[float]:
    ceiling = db_to_lin(ceiling_db)
    knee_start = ceiling * 0.72
    out: list[float] = []
    for x in samples:
        ax = abs(x)
        if ax <= knee_start:
            out.append(x)
        else:
            sign = 1.0 if x >= 0 else -1.0
            excess = (ax - knee_start) / max(1e-9, ceiling - knee_start)
            compressed = knee_start + (ceiling - knee_start) * math.tanh(excess)
            out.append(sign * min(ceiling, compressed))
    return out


def normalize_active_rms(samples: list[float], sr: int, target_db: float, ceiling_db: float) -> list[float]:
    frms, _ = frame_rms_list(samples, sr, FRAME_MS)
    thresh = db_to_lin(SILENCE_THRESH_DB)
    active = [r for r in frms if r > thresh]
    if not active:
        return list(samples)
    cur_rms = math.sqrt(sum(r * r for r in active) / len(active))
    target_rms = db_to_lin(target_db)
    gain = target_rms / max(cur_rms, 1e-9)
    # Guard against runaway gain on near-silent clips
    gain = min(gain, db_to_lin(18.0))
    scaled = [x * gain for x in samples]
    return soft_limit(scaled, ceiling_db)


def process_clip(samples: list[float], sr: int, profile: ClipProfile) -> list[float]:
    # 1. DC offset removal
    mean = sum(samples) / max(1, len(samples))
    x = [s - mean for s in samples]
    # 2. Gentle high-pass + small-speaker presence EQ
    x = highpass_filter(x, sr, profile.hp_cutoff_hz)
    x = peaking_eq(x, sr, profile.presence_freq_hz, profile.presence_gain_db, profile.presence_q)
    # 3. Trim outer excess silence
    x = trim_outer_silence(x, sr, profile.lead_pad_ms, profile.trail_pad_ms)
    # 4. Compress unnatural internal pauses with crossfade splice
    x = compress_internal_pauses(x, sr, profile.max_pause_ms, profile.crossfade_ms)
    # 5. Active-RMS normalization + soft limiter
    x = normalize_active_rms(x, sr, profile.target_active_rms_db, profile.limiter_ceiling_db)
    # 6. Smooth cosine fade-in / fade-out
    x = apply_fades(x, sr, profile.fade_in_ms, profile.fade_out_ms)
    return x


def write_transition_pair(stage1_path: Path, stage2_path: Path, out_path: Path, gap_ms: int = 320) -> float:
    s1, sr1, _, _ = read_wav_mono_f64(stage1_path)
    s2, sr2, _, _ = read_wav_mono_f64(stage2_path)
    if sr1 != SAMPLE_RATE_HZ or sr2 != SAMPLE_RATE_HZ:
        raise ValueError("Expected 16kHz mono WAV for transition preview")
    gap = [0.0] * (SAMPLE_RATE_HZ * gap_ms // 1000)
    combined = s1 + gap + s2
    write_wav_pcm16_mono(out_path, combined, SAMPLE_RATE_HZ)
    return round(len(combined) / SAMPLE_RATE_HZ, 3)


def main() -> int:
    parser = argparse.ArgumentParser(description="Optimize Yunxi V1 WAV assets into V2 audition files.")
    parser.add_argument("--src-dir", type=Path, default=DEFAULT_SRC_DIR, help="Directory with V1 WAV files")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output audition directory")
    args = parser.parse_args()

    src_dir: Path = args.src_dir
    out_dir: Path = args.out_dir
    v1_dir = out_dir / "v1"
    v2_dir = out_dir / "v2"
    pairs_dir = out_dir / "pairs"
    v1_dir.mkdir(parents=True, exist_ok=True)
    v2_dir.mkdir(parents=True, exist_ok=True)
    pairs_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, object]] = []
    for name in TARGET_FILES:
        src_path = src_dir / name
        if not src_path.is_file():
            raise FileNotFoundError(f"Missing V1 asset: {src_path}")
        profile = PROFILES[name]

        # Copy V1 untouched (read-only snapshot for side-by-side audition)
        v1_copy = v1_dir / name
        shutil.copy2(src_path, v1_copy)

        raw_samples, sr, ch, sw = read_wav_mono_f64(src_path)
        if sr != SAMPLE_RATE_HZ or ch != CHANNELS or sw != SAMPLE_WIDTH_BYTES:
            raise ValueError(f"{name}: unexpected format {sr}Hz/{ch}ch/{sw*8}bit")

        before = analyze_samples(raw_samples, sr)
        processed = process_clip(raw_samples, sr, profile)
        v2_path = v2_dir / name
        write_wav_pcm16_mono(v2_path, processed, SAMPLE_RATE_HZ)

        # Re-read quantized PCM16 output for exact reported metrics
        check_samples, chk_sr, chk_ch, chk_sw = read_wav_mono_f64(v2_path)
        after = analyze_samples(check_samples, chk_sr)

        records.append(
            {
                "file": name,
                "role": profile.role,
                "v1_path": str(v1_copy),
                "v2_path": str(v2_path),
                "format": {"sample_rate_hz": chk_sr, "channels": chk_ch, "bits": chk_sw * 8},
                "profile": asdict(profile),
                "v1_metrics": before,
                "v2_metrics": after,
            }
        )

    # Create Stage-1 -> Stage-2 transition previews (320ms natural gap)
    pair_specs = [
        ("pair-v1-breath01-morning.wav", v1_dir / "wake-breath-01.wav", v1_dir / "greet-morning-generic-01.wav"),
        ("pair-v2-breath01-morning.wav", v2_dir / "wake-breath-01.wav", v2_dir / "greet-morning-generic-01.wav"),
        ("pair-v1-breath02-late-night.wav", v1_dir / "wake-breath-02.wav", v1_dir / "greet-late-night-generic-01.wav"),
        ("pair-v2-breath02-late-night.wav", v2_dir / "wake-breath-02.wav", v2_dir / "greet-late-night-generic-01.wav"),
    ]
    pairs = []
    for out_name, p1, p2 in pair_specs:
        dur_s = write_transition_pair(p1, p2, pairs_dir / out_name, gap_ms=320)
        pairs.append({"file": out_name, "stage1": p1.name, "stage2": p2.name, "gap_ms": 320, "duration_s": dur_s})

    manifest = {
        "task": "TASK15.2",
        "version_policy": "V1 untouched original; V2 DSP post-processed; await user audition before promoting",
        "audio_format": "WAV / PCM 16-bit / 16000 Hz / Mono",
        "count": len(records),
        "clips": records,
        "transition_pairs": pairs,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "ok", "count": len(records), "out_dir": str(out_dir), "manifest": str(manifest_path)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
