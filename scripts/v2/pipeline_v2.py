# -*- coding: utf-8 -*-
"""Unified orchestrator for painting-cinema-v2 (Korean & Japanese documentary engine).

Runs Stages 1 -> 2 -> 3:
  1. Dual-Script Mapping (A: tts_text with \\n\\n\\n & spoken numbers/readings, B: display_text)
  2. 2-Step Coarse Silence-Floor Cut (<= -40dB snap) -> Per-Chapter stable-ts align() on (A)
  3. 5-Point Automatic Pre-flight Check Gate (stops immediately on any FAIL)

Usage:
  python -m scripts.v2.pipeline_v2 --timeline <timeline.json> --voice <voice.wav> --work <work_dir> --lang ja --align-and-check
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import align_v2, chapter_cut_v2, dual_script_v2, preflight_v2


def run_stages_1_to_3(
    timeline_path: Path,
    voice_audio_path: Path,
    work_dir: Path,
    language: str = "ja",
    model_name: str = "small",
    extra_dict_path: Path | None = None,
) -> dict:
    assert timeline_path.is_file(), f"Missing timeline: {timeline_path}"
    assert voice_audio_path.is_file(), f"Missing master voice audio: {voice_audio_path}"
    work_dir.mkdir(parents=True, exist_ok=True)

    print("[Stage 1] Building Dual-Script Mapping (A: TTS pronunciation / B: display text)...")
    chapters = chapter_cut_v2.build_chapters_from_timeline(timeline_path)
    manifest = dual_script_v2.build_dual_script_manifest(
        chapters, work_dir, language=language, extra_dict_path=extra_dict_path,
    )
    print(f"  OK: {len(manifest['chapters'])} chapters, {manifest['total_units']} units -> {manifest['tts_script_path']}")

    print("[Stage 2A] Coarse-cutting master audio with -40dB silence-floor snap...")
    chapters_dir = work_dir / "chapters"
    chapters_with_audio = chapter_cut_v2.cut_chapters_with_silence_snap(
        voice_audio_path, manifest["chapters"], chapters_dir,
    )
    (work_dir / "chapters_cut_manifest.json").write_text(
        json.dumps(chapters_with_audio, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    for ch in chapters_with_audio:
        print(
            f"  {ch['chapter_id']}: {ch['start_sec']:6.2f}..{ch['end_sec']:6.2f} "
            f"({ch['duration_sec']:5.2f}s) | head={ch['head_005s_db']:6.1f}dB tail={ch['tail_005s_db']:6.1f}dB"
        )

    print(f"[Stage 2B] Fine per-chapter stable-ts align() on (A) tts_text (model={model_name}, int8, workers=1)...")
    aligned_subs_path = work_dir / "aligned_subtitles_v2.json"
    cache_dir = work_dir / "align_cache"
    aligned_subs = align_v2.align_chapters_dual_script(
        chapters_with_audio,
        out_json=aligned_subs_path,
        cache_dir=cache_dir,
        model_name=model_name,
        language=language,
    )

    tl_src = json.loads(timeline_path.read_text(encoding="utf-8"))
    source_units = tl_src["subtitles"]

    print("[Stage 3] Running 5-Point Automatic Pre-flight Quality Check Gate...")
    report_path = work_dir / "preflight_5checks_report.json"
    report = preflight_v2.run_preflight_5checks(
        source_units=source_units,
        aligned_subs=aligned_subs,
        chapters_with_audio=chapters_with_audio,
        report_path=report_path,
    )
    print("\n" + preflight_v2.format_preflight_5table(report) + "\n")

    tl_v2 = {
        **tl_src,
        "schema_version": "painting-cinema-v2-dual-aligned",
        "subtitles": aligned_subs,
    }
    (work_dir / "timeline_v2_aligned.json").write_text(
        json.dumps(tl_v2, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return report


def main() -> None:
    p = argparse.ArgumentParser(description="painting-cinema-v2 pipeline runner")
    p.add_argument("--timeline", required=True, type=Path)
    p.add_argument("--voice", required=True, type=Path)
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--lang", default="ja", choices=["ja", "ko"])
    p.add_argument("--model", default="small")
    p.add_argument("--dict", dest="extra_dict", type=Path, default=None)
    p.add_argument("--align-and-check", action="store_true")
    args = p.parse_args()

    rep = run_stages_1_to_3(
        timeline_path=args.timeline,
        voice_audio_path=args.voice,
        work_dir=args.work,
        language=args.lang,
        model_name=args.model,
        extra_dict_path=args.extra_dict,
    )
    raise SystemExit(0 if rep["overall"] == "PASS" else 1)


if __name__ == "__main__":
    main()
