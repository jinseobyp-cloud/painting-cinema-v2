"""G1~G8 Smart Hard Gates for painting-cinema-v1."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageFont

from camera_engine import MAX_ZOOM_SCALE, compute_smart_zoom_roi
from core_utils import (
    FORBIDDEN_BGM_TAGS,
    FORBIDDEN_META_TERMS,
    check_glyph_coverage,
    find_system_serif_font,
)


_RIGHTS_LEAK_RE = re.compile(
    r"\(\s*(?:Public\s*Domain|PD|CC0(?:\s*1\.0)?|Wikimedia\s*Commons)\s*\)",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"\[/?(?:gold|red|blue)\]")


def _extract_ending_suffix(text: str) -> str:
    plain = _TAG_RE.sub("", text).strip()
    plain = re.sub(r"[.,!?\"'…\s]+$", "", plain)
    if not plain:
        return ""
    for suffix in ("입니다", "습니다", "네요", "어요", "아요", "죠"):
        if plain.endswith(suffix):
            return suffix
    return plain[-2:] if len(plain) >= 2 else plain


def run_pre_render_gates(project: dict[str, Any], root: Path, timeline: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run G1~G6 and G8 pre-render checks on project.json + timeline."""
    errors: list[str] = []
    warnings: list[str] = []
    font_path = Path(project.get("output", {}).get("font_path") or find_system_serif_font())
    scenes = (timeline or project).get("scenes", [])
    subs = (timeline or {}).get("subtitles", [])

    # Collect all text for G1, G4, G8
    all_texts: list[str] = [str(project.get("title") or "")]
    for sc in scenes:
        for k in ("intertitle_text", "intertitle_sub", "chapter_title"):
            if sc.get(k):
                all_texts.append(str(sc[k]))
        for pl in (sc.get("plaque_lines") or []):
            all_texts.append(str(pl))
        for u in (sc.get("units") or []):
            if u.get("text"):
                all_texts.append(str(u["text"]))
        for c in (sc.get("cues") or []):
            all_texts.append(str(c))
    for s in subs:
        if s.get("text"):
            all_texts.append(str(s["text"]))

    # G1: Glyph coverage (0 Tofu)
    plain_all = _TAG_RE.sub("", "\n".join(all_texts))
    missing = check_glyph_coverage(font_path, plain_all)
    if missing:
        errors.append(f"G1: Font {font_path.name} missing glyphs (Tofu): {missing[:10]}")

    # G2: Evidence & policy_risk_level == 2 blur check
    art_map = {str(a.get("id")): a for a in project.get("artworks", [])}
    for aid, art in art_map.items():
        ev = art.get("evidence_path")
        if ev and not (root / ev).exists():
            errors.append(f"G2: Missing evidence file for {aid}: {ev}")
        if int(art.get("policy_risk_level", 0)) == 2:
            used_scenes = [sc for sc in scenes if sc.get("artwork_id") == aid or sc.get("left_artwork_id") == aid or sc.get("right_artwork_id") == aid]
            for sc in used_scenes:
                if sc.get("shot_type") != "literary_intertitle" and not sc.get("censor_regions"):
                    errors.append(f"G2: Artwork {aid} has policy_risk_level==2 but scene {sc.get('id')} lacks censor_regions")

    # G3: 00:00 cold open & no static > 10s
    if not scenes:
        errors.append("G3: At least 1 scene is required")
    else:
        s0 = scenes[0]
        if s0.get("shot_type") == "literary_intertitle":
            errors.append("G3: 00:00 opening cannot be a static/intertitle cover; must use cold_open_macro or active motion")
        for sc in scenes:
            dur = float(sc.get("duration_sec", 0.0))
            st = str(sc.get("shot_type") or "")
            if dur > 10.0 and st in ("slow_push_in", "slow_pull_out") and sc.get("start_roi") == sc.get("end_roi"):
                errors.append(f"G3: Scene {sc.get('id')} duration {dur:.1f}s > 10s with identical start_roi and end_roi (static)")

    # G4: Anti-Docent (consecutive endings & forbidden meta terms)
    prev_end = ""
    cue_seq = [s["text"] for s in subs] if subs else [
        txt for sc in scenes for txt in (sc.get("cues") or [u.get("text") for u in (sc.get("units") or [])] or ([sc.get("subtitle")] if sc.get("subtitle") else []))
        if txt
    ]
    for txt in cue_seq:
        plain = _TAG_RE.sub("", str(txt))
        for term in FORBIDDEN_META_TERMS:
            if term in plain:
                errors.append(f"G4: Forbidden meta term '{term}' found in '{plain}'")
        end = _extract_ending_suffix(plain)
        if end and prev_end and end == prev_end and end in ("죠", "입니다", "습니다", "네요", "어요", "아요"):
            errors.append(f"G4: Consecutive identical ending '{end}' in '{plain}'")
        prev_end = end

    # G5: Smart Zoom Guard (<= 2.2x)
    for sc in scenes:
        aid = str(sc.get("artwork_id") or "")
        art = art_map.get(aid)
        if art and art.get("width") and art.get("height"):
            for rk in ("start_roi", "end_roi"):
                if isinstance(sc.get(rk), dict):
                    _, _, _, _, eff_z = compute_smart_zoom_roi(sc[rk], int(art["width"]), int(art["height"]), 1920, 1080, MAX_ZOOM_SCALE)
                    if eff_z > MAX_ZOOM_SCALE + 1e-3:
                        errors.append(f"G5: Scene {sc.get('id')} {rk} zoom {eff_z:.2f}x > {MAX_ZOOM_SCALE}x")

    # G6: Subtitle max 2 lines & width <= 72% (1382px @ 1920)
    f46 = ImageFont.truetype(str(font_path), 46)
    for txt in cue_seq:
        plain = _TAG_RE.sub("", str(txt)).strip()
        lines = plain.splitlines()
        if len(lines) > 2:
            errors.append(f"G6: Subtitle exceeds 2 lines: '{plain}'")
        for ln in lines:
            if f46.getlength(ln) > 1920 * 0.72:
                warnings.append(f"G6: Subtitle line will auto-wrap ({f46.getlength(ln):.0f}px > 1382px): '{ln}'")

    # G8: Forbidden BGM tags (project-level + per-track mood_tags & path keywords) & on-screen rights parentheses
    audio_cfg = project.get("audio") or {}
    bgm_tags = {str(t).strip().lower() for t in (audio_cfg.get("bgm_genre_tags") or [])}
    for bt in (audio_cfg.get("bgm_tracks") or []):
        for t in (bt.get("mood_tags") or []):
            bgm_tags.add(str(t).strip().lower())
        bp = Path(str(bt.get("path") or "")).stem.lower()
        for tok in re.split(r"[^a-z0-9]+", bp):
            if tok in FORBIDDEN_BGM_TAGS:
                errors.append(f"G8: Forbidden BGM keyword '{tok}' in track filename '{bt.get('path')}'")
    bad_tags = bgm_tags & FORBIDDEN_BGM_TAGS
    if bad_tags:
        errors.append(f"G8: Forbidden BGM mood tags detected: {sorted(bad_tags)}")
    for sc in scenes:
        for pl in (sc.get("plaque_lines") or []):
            if _RIGHTS_LEAK_RE.search(str(pl)):
                errors.append(f"G8: Legal/rights parenthetical leaked into plaque_lines: '{pl}'")
        for k in ("intertitle_text", "intertitle_sub"):
            if sc.get(k) and _RIGHTS_LEAK_RE.search(str(sc[k])):
                errors.append(f"G8: Legal/rights parenthetical leaked into {k}: '{sc[k]}'")

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


def run_post_render_qa(project: dict[str, Any], video_path: Path | str, root: Path) -> dict[str, Any]:
    """Run G7 (loudness & A-V sync) and media stream checks on final MP4."""
    vp = Path(video_path)
    errors: list[str] = []

    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(vp)
    ], text=True, timeout=30))

    v_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v_stream or not a_stream:
        errors.append("G7: Missing video or audio stream in final MP4")
        return {"ok": False, "errors": errors}

    v_dur = float(v_stream.get("duration") or probe["format"].get("duration") or 0.0)
    a_dur = float(a_stream.get("duration") or probe["format"].get("duration") or 0.0)
    av_delta = abs(v_dur - a_dur)
    if av_delta > 0.05:
        errors.append(f"G7: A-V duration mismatch {av_delta:.3f}s > 0.05s")

    # Measure loudness via ffmpeg loudnorm print_format=json
    ln_proc = subprocess.run(
        ["ffmpeg", "-y", "-nostdin", "-hide_banner", "-i", str(vp), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, check=False, timeout=120,
    )
    stderr_txt = ln_proc.stderr or ""
    m = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", stderr_txt)
    loudness = json.loads(m.group(0)) if m else {}
    if loudness:
        in_i = float(loudness.get("input_i", -99.0))
        in_tp = float(loudness.get("input_tp", 0.0))
        if not (-17.0 <= in_i <= -15.0):
            errors.append(f"G8: Loudness {in_i:.2f} LUFS outside -16.0 ± 1.0 LUFS")
        if in_tp > -1.0:
            errors.append(f"G8: True Peak {in_tp:.2f} dBTP > -1.0 dBTP")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "dimensions": [int(v_stream["width"]), int(v_stream["height"])],
        "fps": v_stream.get("r_frame_rate"),
        "video_duration_sec": round(v_dur, 4),
        "audio_duration_sec": round(a_dur, 4),
        "av_delta_sec": round(av_delta, 4),
        "loudness": loudness,
    }
