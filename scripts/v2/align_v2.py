# -*- coding: utf-8 -*-
"""Stage 2B: Memory-Safe Per-Chapter Forced Alignment (`stable-ts`) on Dual-Script (A).

Key guarantees:
  - Uses lightweight `int8` quantization + `cpu_threads=1` + `num_workers=1` to prevent MemoryError.
  - Runs `model.align()` strictly on **(A) tts_text** (bracket-free, hiragana/hangul numbers & nouns).
  - Maps aligned timestamps strictly 1:1 back onto **(B) display_text** (original kanji, 1849年, 『』).
  - Aligns EACH chapter WAV independently -> ZERO cumulative drift across longform videos.
  - Saves per-chapter JSON cache and calls `gc.collect()` after every chapter.
"""
from __future__ import annotations

import gc
import json
import os
import re
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

# Documentary standard subtitle timing & fade rules (permanent V14 default)
LEAD_IN = 0.06        # Show subtitle 0.06s before voice_start (clamped >= 0.0)
FADE_IN = 0.08        # 80ms crisp fade-in (\fad(80,120))
TAIL_HOLD = 0.50      # Force-extend +0.50s after stable_ts_end (prevents early cut of Japanese endings)
FADE_OUT = 0.12       # 120ms smooth fade-out strictly in the last 0.12s of hold (\fad(80,120))
LINGER = TAIL_HOLD - FADE_OUT  # 0.38s full-opacity hold after voice_end before fade-out
MIN_NEXT_GAP = 0.05   # Clamp new_end = next_start - 0.05s if overlapping
MIN_START_GAP = 0.05  # Keep >= 0.05s gap from previous subtitle end when possible
BREATH_GAP = 0.60     # >= 0.60s silence -> clean empty screen after +0.50s hold


def _norm_chars(text: str) -> str:
    t = text.replace("\r", "").replace("\n", "")
    t = re.sub(r"[『』「」《》〈〉<>[\]\"'“”‘’（）()、。・！？!?—―–…·•\s\u3000]+", "", t)
    return t.strip()


def _load_lightweight_aligner(model_name: str = "small"):
    import stable_whisper

    if hasattr(stable_whisper, "load_faster_whisper"):
        return stable_whisper.load_faster_whisper(
            model_name,
            device="cpu",
            compute_type="int8",
            cpu_threads=1,
            num_workers=1,
        )
    return stable_whisper.load_model(model_name, device="cpu")


def _extract_word_timings(aligned_result) -> list[dict]:
    words: list[dict] = []
    for seg in getattr(aligned_result, "segments", []):
        for w in getattr(seg, "words", []) or []:
            txt = _norm_chars(getattr(w, "word", ""))
            if not txt:
                continue
            s = float(getattr(w, "start", 0.0) or 0.0)
            e = float(getattr(w, "end", s) or s)
            if e < s:
                e = s
            words.append({"text": txt, "start": s, "end": e})
    return words


def _map_words_to_dual_units(
    words: list[dict],
    units: list[dict],
    chapter_id: str,
    chapter_start_sec: float,
    chapter_duration_sec: float,
) -> list[dict]:
    """Map word timings extracted from (A) tts_text 1:1 onto (B) display_text."""
    char_times: list[tuple[float, float]] = []
    for w in words:
        n = len(w["text"])
        s, e = w["start"], w["end"]
        step = (e - s) / float(max(1, n))
        for i in range(n):
            char_times.append((s + i * step, s + (i + 1) * step))

    total_aligned_chars = len(char_times)
    align_texts = [_norm_chars(u.get("align_text") or u.get("tts_text") or u.get("text", "")) for u in units]
    total_gt_chars = sum(max(1, len(at)) for at in align_texts)

    raw_items: list[dict] = []
    cursor = 0
    for u, at in zip(units, align_texts):
        n_ch = max(1, len(at))
        if total_aligned_chars > 0:
            c0 = int(round(cursor * total_aligned_chars / float(max(1, total_gt_chars))))
            c1 = int(round((cursor + n_ch) * total_aligned_chars / float(max(1, total_gt_chars))))
            c0 = max(0, min(total_aligned_chars - 1, c0))
            c1 = max(c0 + 1, min(total_aligned_chars, c1))
            local_s = char_times[c0][0]
            local_e = char_times[c1 - 1][1]
        else:
            local_s = chapter_duration_sec * (cursor / float(max(1, total_gt_chars)))
            local_e = chapter_duration_sec * ((cursor + n_ch) / float(max(1, total_gt_chars)))

        cursor += n_ch
        local_s = max(0.0, min(chapter_duration_sec, local_s))
        local_e = max(local_s + 0.50, min(chapter_duration_sec, local_e))
        display_text = (u.get("display_text") or u.get("text", "")).replace("《", "『").replace("》", "』").strip()
        raw_items.append({
            "scene_id": u.get("scene_id", ""),
            "unit_id": u.get("unit_id", ""),
            "chapter_id": chapter_id,
            "text": display_text,
            "display_text": display_text,
            "tts_text": u.get("tts_text", ""),
            "local_start": round(local_s, 3),
            "local_end": round(local_e, 3),
            "start": round(chapter_start_sec + local_s, 3),
            "end": round(chapter_start_sec + local_e, 3),
            "is_pre_card_last": bool(u.get("is_pre_card_last", False)),
        })

    # Enforce zero overlap (min gap 0.02s) & min duration 0.50s strictly inside chapter bounds
    min_gap = 0.02
    min_dur = 0.50
    for i, item in enumerate(raw_items):
        if i > 0:
            prev_local_end = raw_items[i - 1]["local_end"]
            if item["local_start"] < prev_local_end + min_gap:
                item["local_start"] = round(prev_local_end + min_gap, 3)
        if item["local_end"] < item["local_start"] + min_dur:
            item["local_end"] = round(item["local_start"] + min_dur, 3)

    if raw_items and raw_items[-1]["local_end"] > chapter_duration_sec:
        raw_items[-1]["local_end"] = round(chapter_duration_sec, 3)
        for i in range(len(raw_items) - 1, -1, -1):
            cur = raw_items[i]
            if cur["local_end"] - cur["local_start"] < min_dur:
                cur["local_start"] = round(max(0.0, cur["local_end"] - min_dur), 3)
            if i > 0 and raw_items[i - 1]["local_end"] > cur["local_start"] - min_gap:
                raw_items[i - 1]["local_end"] = round(cur["local_start"] - min_gap, 3)

    for item in raw_items:
        item["start"] = round(chapter_start_sec + item["local_start"], 3)
        item["end"] = round(chapter_start_sec + item["local_end"], 3)

    return apply_subtitle_breathing_rules(raw_items, chapter_start_sec, chapter_duration_sec)


def apply_subtitle_breathing_rules(
    items: list[dict],
    chapter_start_sec: float,
    chapter_duration_sec: float,
    lead_in: float = LEAD_IN,
    fade_in: float = FADE_IN,
    linger: float = LINGER,
    fade_out: float = FADE_OUT,
    breath_gap: float = BREATH_GAP,
    tail_hold: float = TAIL_HOLD,
    min_next_gap: float = MIN_NEXT_GAP,
    min_start_gap: float = MIN_START_GAP,
) -> list[dict]:
    """Documentary standard subtitle timing & fade rules (anti-early-disappearance).

    Enforced invariants:
      1. Entry: appear 0.05~0.08s (default 0.06s) before voice_start, keeping >= 0.05s
         gap from previous subtitle end when possible (never delayed past voice_start).
         Fade-in = 0.10s.
      2. Exit: hold for +0.35s after voice_end (default_end = voice_end + 0.35s).
         If next subtitle starts too soon, hold up to (next_sub_start - 0.08s).
         HARD GUARD: sub_end >= voice_end ALWAYS (never disappear while speaking).
      3. Fade-out: 0.18~0.20s (default 0.19s), strictly inside [voice_end, sub_end],
         so opacity stays 100% crisp through the final spoken syllable.
      4. Silence >= 0.60s: let subtitle cleanly disappear after +0.35s hold.
    """
    out = [dict(x) for x in items]
    n = len(out)
    ch_limit = chapter_duration_sec

    # Preserve raw voice boundaries before applying rules
    voice_bounds: list[tuple[float, float]] = []
    for item in out:
        vs = float(item.get("local_voice_start", item.get("local_start", float(item["start"]) - chapter_start_sec)))
        ve = float(item.get("local_voice_end", item.get("local_end", float(item["end"]) - chapter_start_sec)))
        voice_bounds.append((max(0.0, vs), max(vs, ve)))

    prev_end = -999.0
    for i, item in enumerate(out):
        vs, ve = voice_bounds[i]

        # 1. Entry: lead-in before voice_start, keeping >= min_start_gap from prev end when possible
        sub_start = max(0.0, vs - lead_in)
        if i > 0:
            earliest = prev_end + min_start_gap
            if sub_start < earliest:
                sub_start = min(vs, max(prev_end, earliest))

        # 2. Exit: voice_end + tail_hold (+0.35s), capped at chapter end
        ideal_end = ve + tail_hold
        sub_end = min(ch_limit, ideal_end)

        # 3. Anti-overlap & breathing gap against next subtitle
        if i < n - 1:
            next_vs, _ = voice_bounds[i + 1]
            next_ideal_start = max(0.0, next_vs - lead_in)
            gap = next_vs - ve
            if gap >= breath_gap:
                # Silence >= 0.60s: keep +0.35s hold and clear cleanly before next subtitle
                sub_end = min(ch_limit, ideal_end, next_ideal_start - min_next_gap)
            else:
                # Tight gap: hold up to next_sub_start - 0.08s
                sub_end = min(ch_limit, ideal_end, next_ideal_start - min_next_gap)
            # HARD GUARD: never disappear before voice_end!
            if sub_end < ve:
                sub_end = min(ch_limit, max(ve, min(ideal_end, next_vs - 0.005)))

        sub_end = max(sub_start, min(ch_limit, sub_end))
        prev_end = sub_end

        # 4. Fade-in (0.10s) & Fade-out (0.19s strictly inside [voice_end, sub_end])
        dur = max(0.0, sub_end - sub_start)
        avail_tail = max(0.0, sub_end - ve)
        sub_fade_in = min(fade_in, dur * 0.5) if dur > 0.0 else 0.0
        sub_fade_out = min(fade_out, avail_tail)

        item["local_voice_start"] = round(vs, 3)
        item["local_voice_end"] = round(ve, 3)
        item["voice_start"] = round(chapter_start_sec + vs, 3)
        item["voice_end"] = round(chapter_start_sec + ve, 3)
        item["local_start"] = round(sub_start, 3)
        item["local_end"] = round(sub_end, 3)
        item["start"] = round(chapter_start_sec + item["local_start"], 3)
        item["end"] = round(chapter_start_sec + item["local_end"], 3)
        item["fade_in"] = round(sub_fade_in, 3)
        item["fade_out"] = round(sub_fade_out, 3)

    return out


def apply_tail_hold_rules(
    items: list[dict],
    chapter_start_sec: float,
    chapter_duration_sec: float,
    **kwargs,
) -> list[dict]:
    """Backward-compatible alias delegating to apply_subtitle_breathing_rules."""
    return apply_subtitle_breathing_rules(items, chapter_start_sec, chapter_duration_sec)


def align_chapters_dual_script(
    chapters_with_audio: list[dict],
    out_json: Path,
    cache_dir: Path,
    model_name: str = "small",
    language: str = "ja",
) -> list[dict]:
    """Run independent per-chapter stable-ts align() on (A) tts_text, mapping 1:1 to (B) display_text."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    model = None
    all_aligned: list[dict] = []

    for idx, ch in enumerate(chapters_with_audio):
        ch_id = ch["chapter_id"]
        ch_start = float(ch["start_sec"])
        ch_dur = float(ch["duration_sec"])
        ch_audio = ch["audio_path"]
        units = ch["units"]
        ch_cache = cache_dir / f"{ch_id}_dual_aligned.json"

        if ch_cache.is_file():
            ch_subs = json.loads(ch_cache.read_text(encoding="utf-8"))
            print(f"  [{idx+1}/{len(chapters_with_audio)}] {ch_id} cached ({len(ch_subs)} units)")
            all_aligned.extend(ch_subs)
            continue

        if model is None:
            print(f"Loading lightweight stable-ts ({model_name}, int8, cpu_threads=1, num_workers=1)...")
            model = _load_lightweight_aligner(model_name=model_name)

        # CRITICAL: Align strictly on (A) tts_text (no brackets, spoken readings for numbers/kanji)
        tts_align_script = "\n".join(_norm_chars(u.get("align_text") or u.get("tts_text") or "") for u in units)
        print(f"  [{idx+1}/{len(chapters_with_audio)}] Aligning {ch_id} ({ch_dur:.2f}s, {len(units)} units) with (A) tts_text...")
        res = model.align(ch_audio, tts_align_script, language=language, verbose=False)
        words = _extract_word_timings(res)
        ch_subs = _map_words_to_dual_units(words, units, ch_id, ch_start, ch_dur)

        ch_cache.write_text(json.dumps(ch_subs, ensure_ascii=False, indent=2), encoding="utf-8")
        all_aligned.extend(ch_subs)

        del res, words
        gc.collect()

    if model is not None:
        del model
        gc.collect()

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(all_aligned, ensure_ascii=False, indent=2), encoding="utf-8")
    return all_aligned
