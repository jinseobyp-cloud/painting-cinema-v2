"""Human-First Voice Pipeline (human WAV import + scratch testing mode)."""
from __future__ import annotations

import math
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

from core_utils import _safe_replace

# Clip trim padding & start fade-in guards (protect initial consonants & final endings)
CLIP_HEAD_PAD_SEC = 0.05       # Min leading silence trim margin before initial consonant
CLIP_TAIL_PAD_SEC = 0.15       # Min trailing silence trim margin after final syllable
CLIP_START_FADE_IN_SEC = 0.01  # Max 10ms fade-in so initial attack is preserved


def probe_wav_duration(wav_path: Path | str) -> float:
    """Return exact duration in seconds using wave module (or ffprobe fallback)."""
    p = Path(wav_path)
    try:
        with wave.open(str(p), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return float(frames) / float(max(1, rate))
    except Exception:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            text=True,
            timeout=30,
        ).strip()
        return float(out)


def normalize_wav_48k(src: Path | str, dst: Path | str, trim_silence: bool = True) -> Path:
    """Normalize WAV to 48kHz stereo pcm_s16le, safely trimming silence with head>=0.05s / tail>=0.15s padding."""
    src_p, dst_p = Path(src), Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = dst_p.with_suffix(".tmp.wav")
    if trim_silence:
        af = (
            f"silenceremove=start_periods=1:start_silence={CLIP_HEAD_PAD_SEC:.2f}:start_threshold=-45dB,"
            f"areverse,"
            f"silenceremove=start_periods=1:start_silence={CLIP_TAIL_PAD_SEC:.2f}:start_threshold=-45dB,"
            f"areverse,"
            f"afade=t=in:st=0:d={CLIP_START_FADE_IN_SEC:.3f}"
        )
    else:
        af = f"afade=t=in:st=0:d={CLIP_START_FADE_IN_SEC:.3f}"
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-i", str(src_p),
        "-af", af,
        "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
        str(tmp_p),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    return _safe_replace(tmp_p, dst_p)


def _synthesize_scratch_wav(dst: Path, text: str, sample_rate: int = 48000) -> Path:
    """Generate a clean deterministic scratch WAV proportional to Korean/English syllable count."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    chars = max(6, len([c for c in text if not c.isspace()]))
    dur = max(1.8, min(9.5, chars * 0.14 + 0.6))
    n_samples = int(round(dur * sample_rate))
    tmp = dst.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            t = i / float(sample_rate)
            env = math.sin(math.pi * min(1.0, t / 0.08)) * math.sin(math.pi * min(1.0, (dur - t) / 0.08))
            if t > 0.08 and t < dur - 0.08:
                env = 1.0
            val = int(round(1200.0 * env * math.sin(2.0 * math.pi * 210.0 * t)))
            frames.extend(struct.pack("<hh", val, val))
        wf.writeframes(bytes(frames))
    return _safe_replace(tmp, dst)


def split_subtitles_for_scene_audio(
    scene: dict[str, Any],
    scene_duration: float,
) -> list[dict[str, Any]]:
    """Distribute cue timings across subtitles in a scene WAV by explicit cue_offsets_sec or syllable length."""
    cues = list(scene.get("cues") or [])
    if not cues:
        text = str(scene.get("narration") or scene.get("subtitle") or "").strip()
        if not text:
            return []
        return [{"start": 0.0, "end": scene_duration, "text": text}]

    explicit_offsets = scene.get("cue_offsets_sec")
    if isinstance(explicit_offsets, list) and len(explicit_offsets) == len(cues):
        out: list[dict[str, Any]] = []
        for idx, cue_text in enumerate(cues):
            st = float(explicit_offsets[idx])
            en = float(explicit_offsets[idx + 1]) if idx + 1 < len(explicit_offsets) else scene_duration
            out.append({"start": st, "end": max(st + 0.4, en), "text": str(cue_text).strip()})
        return out

    weights = [max(1, len("".join(str(c).split()))) for c in cues]
    total_w = float(sum(weights))
    cursor = 0.0
    out = []
    for idx, (cue_text, w) in enumerate(zip(cues, weights)):
        dur = scene_duration * (w / total_w)
        en = scene_duration if idx == len(cues) - 1 else (cursor + dur)
        out.append({"start": round(cursor, 3), "end": round(en, 3), "text": str(cue_text).strip()})
        cursor = en
    return out


def prepare_voice_tracks(
    project: dict[str, Any],
    root: Path,
    mode: str = "human",
    sample_units: int | None = None,
) -> dict[str, Any]:
    """Process human WAVs (unit or scene_audio) or generate scratch WAVs into build/voice/."""
    voice_dir = root / "build" / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)
    processed: list[dict[str, Any]] = []
    count = 0

    for scene in project.get("scenes", []):
        sid = str(scene.get("id"))
        scene_audio_rel = scene.get("scene_audio")
        if scene_audio_rel:
            if sample_units is not None and count >= sample_units:
                break
            src = (root / scene_audio_rel) if not Path(scene_audio_rel).is_absolute() else Path(scene_audio_rel)
            dst = voice_dir / f"{sid}_scene.wav"
            if mode == "scratch" and not src.exists():
                combined_text = " ".join(str(c) for c in (scene.get("cues") or [scene.get("subtitle", "")]))
                _synthesize_scratch_wav(dst, combined_text)
            else:
                normalize_wav_48k(src, dst, trim_silence=bool(scene.get("trim_silence", True)))
            dur = probe_wav_duration(dst)
            processed.append({"scene_id": sid, "kind": "scene_audio", "path": str(dst), "duration": dur})
            count += 1
            continue

        for uidx, unit in enumerate(scene.get("units") or []):
            if sample_units is not None and count >= sample_units:
                break
            uid = str(unit.get("id") or f"{sid}_u{uidx+1:02d}")
            wav_rel = unit.get("audio")
            dst = voice_dir / f"{uid}.wav"
            if wav_rel and (root / wav_rel).exists():
                normalize_wav_48k(root / wav_rel, dst, trim_silence=bool(unit.get("trim_silence", True)))
            elif mode == "scratch":
                _synthesize_scratch_wav(dst, str(unit.get("text") or ""))
            else:
                raise FileNotFoundError(f"Missing human WAV for unit {uid}: {wav_rel}")
            dur = probe_wav_duration(dst)
            processed.append({"scene_id": sid, "unit_id": uid, "kind": "unit", "path": str(dst), "duration": dur})
            count += 1

    return {"ok": True, "mode": mode, "tracks": processed}
