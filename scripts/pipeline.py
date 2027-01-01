"""Unified CLI Pipeline for painting-cinema-v1 (doctor, init, acquire, voice, plan, validate, render, deliver)."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from acquire import acquire_artwork
from audio_mixer import mix_three_bus_audio, mux_video_and_audio
from camera_engine import render_scene_frame
from core_utils import _safe_replace, find_system_serif_font, strip_rights_parentheses
from qa_gates import run_post_render_qa, run_pre_render_gates
from renderer import render_video
from thumbnail_builder import build_thumbnail
from timeline_engine import build_timeline
from voice_pipeline import prepare_voice_tracks


def cmd_doctor() -> dict[str, Any]:
    import PIL
    import fontTools
    serif = find_system_serif_font()
    warnings: list[str] = []
    if serif.name.lower() == "batang.ttc":
        msg = "[WARN] Fallback to batang.ttc; NotoSerifKR-SemiBold.ttf not found in assets/fonts/"
        warnings.append(msg)
        print(msg, file=sys.stderr, flush=True)
    return {
        "ok": True,
        "python": sys.version.split()[0],
        "pillow": PIL.__version__,
        "fonttools": fontTools.__version__,
        "ffmpeg": shutil.which("ffmpeg"),
        "ffprobe": shutil.which("ffprobe"),
        "serif_font": str(serif),
        "warnings": warnings,
    }


def cmd_init(project_dir: Path, fmt: str = "single_essay") -> dict[str, Any]:
    project_dir.mkdir(parents=True, exist_ok=True)
    for sub in ("assets/artworks", "assets/bgm", "assets/sfx", "evidence", "build/review", "release"):
        (project_dir / sub).mkdir(parents=True, exist_ok=True)
    pj = {
        "schema_version": "1.0",
        "format": fmt,
        "language": "ko",
        "title": "Untitled Painting Cinema",
        "output": {"width": 1920, "height": 1080, "fps": 30, "font_path": str(find_system_serif_font())},
        "audio": {"voice_mode": "human", "bgm_genre_tags": ["chamber_strings"], "bgm_tracks": [], "sfx_events": []},
        "artworks": [],
        "scenes": [],
    }
    p_path = project_dir / "project.json"
    if not p_path.exists():
        p_path.write_text(json.dumps(pj, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "project": str(p_path), "format": fmt}


def generate_storyboard_sheet(project: dict[str, Any], timeline: dict[str, Any], root: Path) -> Path:
    """Render build/review/storyboard_sheet.jpg showing start/mid/end frames of every scene."""
    scenes = timeline.get("scenes", [])
    subs = timeline.get("subtitles", [])
    font_path = Path(project.get("output", {}).get("font_path") or find_system_serif_font())
    art_sources = {}
    for art in project.get("artworks", []):
        p = Path(art["image_path"])
        if not p.is_absolute():
            p = root / p
        art_sources[str(art["id"])] = Image.open(p).convert("RGB")

    tile_w, tile_h = 480, 270
    cols = 3
    rows = max(1, len(scenes))
    sheet = Image.new("RGB", (tile_w * cols, tile_h * rows), (12, 12, 14))
    draw = ImageDraw.Draw(sheet)

    for ridx, sc in enumerate(scenes):
        dur = float(sc["duration_sec"])
        sc_start = float(sc["start_sec"])
        sc_subs = [s for s in subs if s.get("scene_id") == sc["id"]]
        for cidx, lt in enumerate((0.1, dur * 0.5, max(0.1, dur - 0.1))):
            abs_t = sc_start + lt
            act_sub = next((s["text"] for s in sc_subs if float(s["start"]) <= abs_t <= float(s["end"])), None)
            fr = render_scene_frame(sc, art_sources, (tile_w, tile_h), lt, dur, font_path, active_subtitle=act_sub, scrim_alpha_t=1.0 if act_sub else 0.0)
            x, y = cidx * tile_w, ridx * tile_h
            sheet.paste(fr, (x, y))
            draw.text((x + 10, y + 8), f"{sc['id']} ({sc['shot_type']}) {lt:.1f}s", fill=(255, 220, 120))

    out_p = root / "build" / "review" / "storyboard_sheet.jpg"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_suffix(".tmp.jpg")
    sheet.save(tmp_p, format="JPEG", quality=90)
    return _safe_replace(tmp_p, out_p)


def cmd_plan(root: Path) -> dict[str, Any]:
    pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
    tl = build_timeline(pj, root)
    sb = generate_storyboard_sheet(pj, tl, root)
    return {"ok": True, "total_duration_sec": tl["total_duration_sec"], "total_frames": tl["total_frames"], "storyboard_sheet": str(sb)}


def cmd_deliver(root: Path) -> dict[str, Any]:
    pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
    tl = json.loads((root / "build" / "timeline.json").read_text(encoding="utf-8"))
    lang = str(pj.get("language") or "ko")
    rel = root / "release"
    rel.mkdir(parents=True, exist_ok=True)

    final_src = root / "build" / f"final_{lang}.mp4"
    final_dst = rel / f"final_{lang}.mp4"
    if final_src.exists():
        shutil.copy2(final_src, final_dst)

    clean_src = root / "build" / "clean_master.mp4"
    if clean_src.exists():
        shutil.copy2(clean_src, rel / "clean_master.mp4")

    for fn in ("captions.srt", "captions.ass", "chapters.txt", "timeline.json", "qa.json"):
        src = root / "build" / fn
        if src.exists():
            shutil.copy2(src, rel / fn)

    thumb_path = build_thumbnail(pj, root, rel / "thumbnail.jpg")

    # description.txt with rights transferred here
    art_lines = [
        f"- {a.get('title', '')} ({a.get('date_display', '')}), {a.get('artist', '')} — {a.get('collection', '')} [{a.get('rights_basis', 'Public-Domain')}]"
        for a in pj.get("artworks", [])
    ]
    chaps = (root / "build" / "chapters.txt").read_text(encoding="utf-8") if (root / "build" / "chapters.txt").exists() else ""
    desc = f"{strip_rights_parentheses(pj.get('title', ''))}\n\n[작품 및 소장처]\n" + "\n".join(art_lines) + f"\n\n[챕터]\n{chaps}"
    (rel / "description.txt").write_text(desc.strip() + "\n", encoding="utf-8")

    # rights-report.md
    ev_lines = [f"# Rights Report — {pj.get('title', '')}\n"]
    for a in pj.get("artworks", []):
        ev_lines.append(f"- **{a.get('id')}**: {a.get('rights_basis')} (`{a.get('evidence_path')}`), risk_level={a.get('policy_risk_level', 0)}")
    (rel / "rights-report.md").write_text("\n".join(ev_lines) + "\n", encoding="utf-8")

    return {"ok": True, "release_dir": str(rel), "thumbnail": str(thumb_path), "final": str(final_dst)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Painting Cinema V1 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor")
    p_init = sub.add_parser("init")
    p_init.add_argument("--project", required=True)
    p_init.add_argument("--format", default="single_essay", choices=["single_essay", "anthology"])

    p_acq = sub.add_parser("acquire")
    p_acq.add_argument("--project", required=True)
    p_acq.add_argument("--url")
    p_acq.add_argument("--file")
    p_acq.add_argument("--id", default="art_01")

    p_voice = sub.add_parser("voice")
    p_voice.add_argument("--project", required=True)
    p_voice.add_argument("--mode", default="human", choices=["human", "scratch"])
    p_voice.add_argument("--sample-units", type=int)

    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--project", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--project", required=True)

    p_ren = sub.add_parser("render")
    p_ren.add_argument("--project", required=True)
    p_ren.add_argument("--draft", action="store_true")
    p_ren.add_argument("--master", action="store_true")
    p_ren.add_argument("--dual-master", action="store_true")
    p_ren.add_argument("--upscale-4k", action="store_true")

    p_del = sub.add_parser("deliver")
    p_del.add_argument("--project", required=True)

    args = parser.parse_args()
    if args.cmd == "doctor":
        print(json.dumps(cmd_doctor(), ensure_ascii=False, indent=2))
        return 0

    proj_arg = Path(args.project)
    root = proj_arg.parent if proj_arg.name == "project.json" else proj_arg

    if args.cmd == "init":
        print(json.dumps(cmd_init(root, args.format), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "acquire":
        res = acquire_artwork(root, url=args.url, local_file=args.file, artwork_id=args.id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "voice":
        pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
        print(json.dumps(prepare_voice_tracks(pj, root, mode=args.mode, sample_units=args.sample_units), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "plan":
        print(json.dumps(cmd_plan(root), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "validate":
        pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
        tl = json.loads((root / "build" / "timeline.json").read_text(encoding="utf-8")) if (root / "build" / "timeline.json").exists() else None
        res = run_pre_render_gates(pj, root, tl)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "render":
        pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
        tl = build_timeline(pj, root)
        val = run_pre_render_gates(pj, root, tl)
        if not val["ok"]:
            print(json.dumps(val, ensure_ascii=False, indent=2))
            return 1
        ren = render_video(pj, tl, root, draft=args.draft, dual_master=args.dual_master, upscale_4k=args.upscale_4k)
        audio_m4a = mix_three_bus_audio(pj, tl, root, root / "build" / "mix.m4a")
        lang = str(pj.get("language") or "ko")
        final_name = f"final_{'draft' if args.draft else lang}.mp4"
        final_mp4 = mux_video_and_audio(ren["video_path"], audio_m4a, root / "build" / final_name)
        out_res: dict[str, Any] = {"ok": True, "final": str(final_mp4), "draft": args.draft}
        if args.dual_master and ren.get("clean_video_path"):
            clean_mp4 = mux_video_and_audio(ren["clean_video_path"], audio_m4a, root / "build" / "clean_master.mp4")
            out_res["clean_master"] = str(clean_mp4)
        if not args.draft:
            qa = run_post_render_qa(pj, final_mp4, root)
            (root / "build" / "qa.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2), encoding="utf-8")
            out_res["qa"] = qa
            if not qa["ok"]:
                print(json.dumps(out_res, ensure_ascii=False, indent=2))
                return 1
        print(json.dumps(out_res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "deliver":
        print(json.dumps(cmd_deliver(root), ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
