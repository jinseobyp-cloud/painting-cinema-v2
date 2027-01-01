"""Timeline Engine — Single Source of Truth at integer frame boundaries (24fps / 30fps)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from core_utils import _safe_replace, strip_rights_parentheses
from voice_pipeline import probe_wav_duration, split_subtitles_for_scene_audio


_TAG_RE = re.compile(r"\[/?(?:gold|red|blue)\]")


def _fmt_srt_time(sec: float) -> str:
    ms = max(0, int(round(sec * 1000)))
    hh, rem = divmod(ms, 3600000)
    mm, rem = divmod(rem, 60000)
    ss, ms = divmod(rem, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _fmt_ass_time(sec: float) -> str:
    cs = max(0, int(round(sec * 100)))
    hh, rem = divmod(cs, 360000)
    mm, rem = divmod(rem, 6000)
    ss, cs = divmod(rem, 100)
    return f"{hh:d}:{mm:02d}:{ss:02d}.{cs:02d}"


def _fmt_chapter_time(sec: float) -> str:
    total = max(0, int(sec))
    mm, ss = divmod(total, 60)
    hh, mm = divmod(mm, 60)
    return f"{hh:d}:{mm:02d}:{ss:02d}" if hh > 0 else f"{mm:02d}:{ss:02d}"


def build_timeline(
    project: dict[str, Any],
    root: Path,
    fps: int = 30,
) -> dict[str, Any]:
    """Compile integer-frame timeline.json, captions.srt, captions.ass, and chapters.txt."""
    fps = int(project.get("output", {}).get("fps") or fps)
    voice_dir = root / "build" / "voice"
    scenes_out: list[dict[str, Any]] = []
    subtitles_out: list[dict[str, Any]] = []
    chapters_out: list[dict[str, Any]] = []

    frame_cursor = 0
    for sidx, scene in enumerate(project.get("scenes", [])):
        sid = str(scene.get("id") or f"scene_{sidx+1:02d}")
        pause_after = float(scene.get("pause_after_sec", 0.35))
        scene_wav = voice_dir / f"{sid}_scene.wav"
        cue_items: list[dict[str, Any]] = []
        voice_tracks: list[dict[str, Any]] = []

        if scene_wav.exists():
            dur_wav = probe_wav_duration(scene_wav)
            scene_dur = max(float(scene.get("min_duration_sec", 0.0)), dur_wav + pause_after)
            voice_tracks.append({"path": str(scene_wav), "offset_sec": 0.0, "duration": dur_wav})
            for c in split_subtitles_for_scene_audio(scene, dur_wav):
                cue_items.append(c)
        elif scene.get("units"):
            u_cursor = 0.0
            for uidx, unit in enumerate(scene.get("units") or []):
                uid = str(unit.get("id") or f"{sid}_u{uidx+1:02d}")
                uwav = voice_dir / f"{uid}.wav"
                udur = probe_wav_duration(uwav) if uwav.exists() else max(1.8, len(str(unit.get("text", ""))) * 0.14)
                upause = float(unit.get("pause_after_sec", 0.25))
                if uwav.exists():
                    voice_tracks.append({"path": str(uwav), "offset_sec": u_cursor, "duration": udur})
                txt = str(unit.get("text") or "").strip()
                if txt:
                    cue_items.append({"start": u_cursor, "end": u_cursor + udur, "text": txt})
                u_cursor += udur + upause
            scene_dur = max(float(scene.get("min_duration_sec", 0.0)), u_cursor + pause_after)
        else:
            scene_dur = float(scene.get("duration_sec", 5.0))
            txt = str(scene.get("subtitle") or "").strip()
            if txt:
                cue_items.append({"start": 0.0, "end": scene_dur, "text": txt})

        frame_count = max(1, int(round(scene_dur * fps)))
        exact_dur = frame_count / float(fps)
        start_sec = frame_cursor / float(fps)
        end_sec = (frame_cursor + frame_count) / float(fps)

        for c in cue_items:
            subtitles_out.append({
                "scene_id": sid,
                "start": round(start_sec + float(c["start"]), 4),
                "end": round(min(end_sec, start_sec + float(c["end"])), 4),
                "text": str(c["text"]),
            })

        if scene.get("chapter_title"):
            chapters_out.append({"time": start_sec, "title": strip_rights_parentheses(str(scene["chapter_title"]))})

        scenes_out.append({
            "id": sid,
            "artwork_id": scene.get("artwork_id"),
            "left_artwork_id": scene.get("left_artwork_id"),
            "right_artwork_id": scene.get("right_artwork_id"),
            "active_side": scene.get("active_side"),
            "shot_type": scene.get("shot_type", "slow_push_in"),
            "easing": scene.get("easing", "cubic_in_out"),
            "transition": scene.get("transition") or scene.get("transition_in") or "hard_cut",
            "start_roi": scene.get("start_roi"),
            "end_roi": scene.get("end_roi"),
            "spotlight": scene.get("spotlight"),
            "spotlights": scene.get("spotlights"),
            "gamma_lift": scene.get("gamma_lift", "auto"),
            "exposure_lift": float(scene.get("exposure_lift", 1.0)),
            "censor_regions": scene.get("censor_regions"),
            "bg_color": scene.get("bg_color"),
            "zoom_from": scene.get("zoom_from", 1.00),
            "zoom_to": scene.get("zoom_to", 1.03),
            "plaque_lines": scene.get("plaque_lines"),
            "intertitle_text": scene.get("intertitle_text"),
            "intertitle_sub": scene.get("intertitle_sub"),
            "lock_accent_color": bool(scene.get("lock_accent_color", False)),
            "start_frame": frame_cursor,
            "end_frame": frame_cursor + frame_count,
            "frame_count": frame_count,
            "start_sec": round(start_sec, 4),
            "end_sec": round(end_sec, 4),
            "duration_sec": round(exact_dur, 4),
            "voice_tracks": [
                {"path": vt["path"], "timeline_offset_sec": round(start_sec + vt["offset_sec"], 4), "duration": vt["duration"]}
                for vt in voice_tracks
            ],
        })
        frame_cursor += frame_count

    timeline = {
        "schema_version": "1.0",
        "fps": fps,
        "total_frames": frame_cursor,
        "total_duration_sec": round(frame_cursor / float(fps), 4),
        "scenes": scenes_out,
        "subtitles": subtitles_out,
        "chapters": chapters_out,
    }

    build_dir = root / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    tmp_tl = build_dir / "timeline.tmp.json"
    tmp_tl.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    _safe_replace(tmp_tl, build_dir / "timeline.json")

    # Write captions.srt
    srt_lines: list[str] = []
    for idx, sub in enumerate(subtitles_out, 1):
        plain = _TAG_RE.sub("", sub["text"])
        srt_lines.append(f"{idx}\n{_fmt_srt_time(sub['start'])} --> {_fmt_srt_time(sub['end'])}\n{plain}\n")
    (build_dir / "captions.srt").write_text("\n".join(srt_lines), encoding="utf-8")

    # Write captions.ass
    ass_header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: CinemaSerif,Batang,46,&H00ECF4F7,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,2,2,268,268,90,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    ass_events = [
        f"Dialogue: 0,{_fmt_ass_time(s['start'])},{_fmt_ass_time(s['end'])},CinemaSerif,,0,0,0,,{_TAG_RE.sub('', s['text']).replace(chr(10), r'\\N')}"
        for s in subtitles_out
    ]
    (build_dir / "captions.ass").write_text(ass_header + "\n".join(ass_events) + "\n", encoding="utf-8")

    # Write chapters.txt
    if not chapters_out and scenes_out:
        chapters_out = [{"time": 0.0, "title": strip_rights_parentheses(str(project.get("title") or "Opening"))}]
    chap_lines = [f"{_fmt_chapter_time(c['time'])} {c['title']}" for c in chapters_out]
    (build_dir / "chapters.txt").write_text("\n".join(chap_lines) + "\n", encoding="utf-8")

    return timeline
