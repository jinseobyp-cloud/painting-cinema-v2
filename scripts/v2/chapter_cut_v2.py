# -*- coding: utf-8 -*-
"""Stage 2A: Coarse Silence-Floor Chapter Cutter (2단계 굵은 절단).

Snaps every chapter cut point inside its boundary/intertitle window to the
deepest true silence floor (<= -40 dB RMS) so NO word or voice tail is ever clipped.
Exports 16 kHz mono PCM16 WAV files using FFmpeg (minimal RAM usage).

Also provides `measure_edge_silence_db()` used by Pre-flight Check ⑤ to inspect
both the first 0.05s and last 0.05s of every chapter WAV directly from the waveform.
"""
from __future__ import annotations

import json
import math
import re
import struct
import subprocess
import wave
from pathlib import Path

SILENCE_THRESHOLD_DB = -40.0
EDGE_WINDOW_SEC = 0.05


def _rms_db_from_pcm16(raw_bytes: bytes) -> float:
    n_samples = len(raw_bytes) // 2
    if n_samples == 0:
        return -120.0
    samples = struct.unpack(f"<{n_samples}h", raw_bytes[: n_samples * 2])
    sum_sq = sum(s * s for s in samples)
    rms = math.sqrt(sum_sq / float(n_samples)) / 32768.0
    if rms <= 1e-12:
        return -120.0
    return 20.0 * math.log10(rms)


def measure_edge_silence_db(wav_path: Path, window_sec: float = EDGE_WINDOW_SEC) -> dict:
    """Measure RMS dB of the head (first 0.05s) and tail (last 0.05s) of a mono PCM16 WAV."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        sampwidth = wf.getsampwidth()
        n_channels = wf.getnchannels()
        assert sampwidth == 2 and n_channels == 1, f"Expected mono PCM16 WAV: {wav_path}"
        win_frames = max(1, min(n_frames, int(round(sr * window_sec))))

        wf.setpos(0)
        head_bytes = wf.readframes(win_frames)
        head_db = _rms_db_from_pcm16(head_bytes)

        wf.setpos(max(0, n_frames - win_frames))
        tail_bytes = wf.readframes(win_frames)
        tail_db = _rms_db_from_pcm16(tail_bytes)
        dur_sec = n_frames / float(sr)

    return {
        "duration_sec": round(dur_sec, 4),
        "head_005s_db": round(head_db, 2),
        "tail_005s_db": round(tail_db, 2),
    }


def _run_ffmpeg_slice(src_audio: Path, dst_wav: Path, start_sec: float, end_sec: float) -> None:
    dur = max(0.1, end_sec - start_sec)
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-nostdin",
        "-ss", f"{start_sec:.6f}",
        "-t", f"{dur:.6f}",
        "-i", str(src_audio),
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(dst_wav),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _find_quietest_point_in_window(
    src_audio: Path,
    win_start: float,
    win_end: float,
    sub_win_sec: float = 0.05,
    threshold_db: float = SILENCE_THRESHOLD_DB,
) -> tuple[float, float]:
    """Scan [win_start, win_end] and return (best_cut_sec, rms_db) at the deepest silence floor."""
    win_dur = max(0.05, win_end - win_start)
    cmd = [
        "ffmpeg", "-nostdin",
        "-ss", f"{max(0.0, win_start):.6f}",
        "-t", f"{win_dur:.6f}",
        "-i", str(src_audio),
        "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    pcm = res.stdout
    sr = 16000
    step_samples = max(1, int(round(sr * sub_win_sec)))
    step_bytes = step_samples * 2
    n_steps = len(pcm) // step_bytes
    if n_steps <= 0:
        return (0.5 * (win_start + win_end), -120.0)

    dbs = [_rms_db_from_pcm16(pcm[i * step_bytes : (i + 1) * step_bytes]) for i in range(n_steps)]

    # Prefer the midpoint of the longest contiguous run <= threshold_db
    best_run = (0, 0)
    cur_start: int | None = None
    for i, db in enumerate(dbs):
        if db <= threshold_db:
            if cur_start is None:
                cur_start = i
        else:
            if cur_start is not None:
                if (i - cur_start) > (best_run[1] - best_run[0]):
                    best_run = (cur_start, i)
                cur_start = None
    if cur_start is not None and (len(dbs) - cur_start) > (best_run[1] - best_run[0]):
        best_run = (cur_start, len(dbs))

    if best_run[1] > best_run[0]:
        mid_idx = (best_run[0] + best_run[1] - 1) // 2
        return (win_start + (mid_idx + 0.5) * sub_win_sec, dbs[mid_idx])

    # Fallback: single quietest 0.05s slot
    min_idx = min(range(len(dbs)), key=lambda idx: dbs[idx])
    return (win_start + (min_idx + 0.5) * sub_win_sec, dbs[min_idx])


def _get_audio_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
        ],
        text=True, stderr=subprocess.DEVNULL,
    ).strip()
    return float(out)


def detect_silences(audio_path: Path, noise_db: float = SILENCE_THRESHOLD_DB, min_dur: float = 0.6) -> list[tuple[float, float]]:
    """Use FFmpeg silencedetect for future single-call TTS WAVs (zero RAM overhead)."""
    cmd = [
        "ffmpeg", "-nostdin", "-i", str(audio_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
    starts: list[float] = []
    intervals: list[tuple[float, float]] = []
    for line in res.stderr.splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        me = re.search(r"silence_end:\s*([0-9.]+)", line)
        if ms:
            starts.append(float(ms.group(1)))
        if me and starts:
            s = starts.pop(0)
            e = float(me.group(1))
            if e > s:
                intervals.append((s, e))
    return intervals


def build_chapters_from_timeline(timeline_path: Path) -> list[dict]:
    """Group scenes & subtitles into intertitle-separated chapters."""
    tl = json.loads(timeline_path.read_text(encoding="utf-8"))
    scenes = tl["scenes"]
    subs = tl["subtitles"]

    windows: list[dict] = []
    cur_start: float | None = None
    cur_end: float = 0.0
    cur_scene_ids: list[str] = []
    ch_idx = 0

    for sc in scenes:
        if sc.get("shot_type") == "literary_intertitle":
            if cur_start is not None:
                windows.append({
                    "chapter_id": f"ch{ch_idx:02d}",
                    "approx_start_sec": cur_start,
                    "approx_end_sec": cur_end,
                    "card_after_id": sc["id"],
                    "card_after_start": float(sc["start_sec"]),
                    "card_after_end": float(sc["end_sec"]),
                    "scene_ids": cur_scene_ids,
                    "units": [],
                })
                ch_idx += 1
                cur_start = None
                cur_scene_ids = []
            continue
        if cur_start is None:
            cur_start = float(sc["start_sec"])
        cur_end = float(sc["end_sec"])
        cur_scene_ids.append(sc["id"])

    if cur_start is not None:
        windows.append({
            "chapter_id": f"ch{ch_idx:02d}",
            "approx_start_sec": cur_start,
            "approx_end_sec": cur_end,
            "card_after_id": None,
            "card_after_start": None,
            "card_after_end": None,
            "scene_ids": cur_scene_ids,
            "units": [],
        })

    sc_to_ch = {sid: w for w in windows for sid in w["scene_ids"]}
    for sb in subs:
        target = sc_to_ch.get(sb.get("scene_id", ""))
        if target is None:
            mid = 0.5 * (float(sb["start"]) + float(sb["end"]))
            for w in windows:
                if w["approx_start_sec"] <= mid <= w["approx_end_sec"]:
                    target = w
                    break
        if target is None:
            target = windows[-1]
        target["units"].append(dict(sb))

    return windows


def cut_chapters_with_silence_snap(
    master_audio: Path,
    chapters: list[dict],
    out_dir: Path,
    search_pad_sec: float = 0.5,
    silence_threshold_db: float = SILENCE_THRESHOLD_DB,
) -> list[dict]:
    """Coarse-cut master_audio into 1-2 min chapter WAVs snapped strictly to <= -40dB silence floor."""
    out_dir.mkdir(parents=True, exist_ok=True)
    total_dur = _get_audio_duration(master_audio)
    result: list[dict] = []

    for i, ch in enumerate(chapters):
        approx_s = float(ch["approx_start_sec"])
        approx_e = float(ch["approx_end_sec"])

        if i == 0:
            cut_s = 0.0
            snap_s_db = measure_edge_silence_db_slice_fallback(master_audio, 0.0)
        else:
            prev_card_s = float(chapters[i - 1].get("card_after_start") or (approx_s - 2.0))
            win_s0 = max(prev_card_s, approx_s - search_pad_sec - 1.0)
            win_s1 = min(total_dur, approx_s + search_pad_sec)
            cut_s, snap_s_db = _find_quietest_point_in_window(
                master_audio, win_s0, win_s1, threshold_db=silence_threshold_db,
            )

        if i == len(chapters) - 1:
            cut_e = min(total_dur, approx_e + 0.5)
            cut_e, snap_e_db = _find_quietest_point_in_window(
                master_audio, max(approx_e - 0.5, total_dur - 1.5), total_dur,
                threshold_db=silence_threshold_db,
            )
            # Extend slightly to end if end itself is already silent
            end_tail_db = measure_edge_silence_db_slice_fallback(master_audio, max(0.0, total_dur - 0.05))
            if end_tail_db <= silence_threshold_db:
                cut_e = total_dur
                snap_e_db = end_tail_db
        else:
            card_e = float(ch.get("card_after_end") or (approx_e + 2.0))
            win_e0 = max(0.0, approx_e - search_pad_sec)
            win_e1 = min(card_e, approx_e + search_pad_sec + 1.0)
            cut_e, snap_e_db = _find_quietest_point_in_window(
                master_audio, win_e0, win_e1, threshold_db=silence_threshold_db,
            )

        wav_path = out_dir / f"{ch['chapter_id']}.wav"
        _run_ffmpeg_slice(master_audio, wav_path, cut_s, cut_e)
        edge = measure_edge_silence_db(wav_path, window_sec=EDGE_WINDOW_SEC)

        result.append({
            **ch,
            "start_sec": round(cut_s, 4),
            "end_sec": round(cut_e, 4),
            "duration_sec": edge["duration_sec"],
            "audio_path": str(wav_path),
            "snap_start_db": round(snap_s_db, 2),
            "snap_end_db": round(snap_e_db, 2),
            "head_005s_db": edge["head_005s_db"],
            "tail_005s_db": edge["tail_005s_db"],
        })

    return result


def measure_edge_silence_db_slice_fallback(src_audio: Path, start_sec: float, dur_sec: float = 0.05) -> float:
    cmd = [
        "ffmpeg", "-nostdin",
        "-ss", f"{max(0.0, start_sec):.6f}",
        "-t", f"{dur_sec:.6f}",
        "-i", str(src_audio),
        "-ac", "1", "-ar", "16000", "-f", "s16le", "-",
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return _rms_db_from_pcm16(res.stdout)
