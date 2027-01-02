"""Scene-Cached Parallel Cinema Renderer (Pillow -> FFmpeg rawvideo -> H.264 concat)."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from concurrent.futures import ProcessPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance

from camera_engine import composite_cinema_subtitle, render_scene_frame
from core_utils import _safe_replace, find_system_serif_font

_WORKER_ART_SOURCES: dict[str, Image.Image] = {}

# Netflix documentary subtitle breathing formula defaults (seconds)
LEAD_IN = 0.08      # Show subtitle 80ms before voice_start (clamped >= 0.0)
FADE_IN = 0.12      # 120ms crisp fade-in
LINGER = 0.20       # 200ms full-opacity linger after voice_end
FADE_OUT = 0.28     # 280ms smooth fade-out (default end = voice_end + 0.48s)
BREATH_GAP = 0.45   # Clean empty-screen breathing threshold between sentences


def _init_worker(art_paths_str: dict[str, str]) -> None:
    """Pre-load artwork images once per worker process."""
    global _WORKER_ART_SOURCES
    _WORKER_ART_SOURCES = {aid: Image.open(p).convert("RGB") for aid, p in art_paths_str.items()}


def _load_artworks(project: dict[str, Any], root: Path) -> dict[str, Image.Image]:
    out: dict[str, Image.Image] = {}
    for art in project.get("artworks", []):
        aid = str(art.get("id"))
        p = Path(art["image_path"])
        if not p.is_absolute():
            p = root / p
        out[aid] = Image.open(p).convert("RGB")
    return out


_VISUAL_SCENE_KEYS = (
    "id", "artwork_id", "left_artwork_id", "right_artwork_id", "active_side",
    "shot_type", "easing", "transition", "start_roi", "end_roi",
    "spotlight", "spotlights", "gamma_lift", "exposure_lift", "censor_regions",
    "bg_color", "zoom_from", "zoom_to", "plaque_lines", "intertitle_text",
    "intertitle_sub", "lock_accent_color", "frame_count", "duration_sec",
    "spotlight_delay_sec", "spotlight_fade_in_sec", "dim_alpha", "spot_gamma",
    "inner_brightness", "inner_contrast", "halogen_tint", "feather_ratio",
)


def _to_relative_subtitles(scene: dict[str, Any], subtitles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scene_start = float(scene.get("start_sec") or 0.0)
    dur = float(scene.get("duration_sec") or 0.0)
    out: list[dict[str, Any]] = []
    for s in subtitles:
        rs = max(0.0, round(float(s["start"]) - scene_start, 4))
        re_ = min(dur, round(float(s["end"]) - scene_start, 4))
        item: dict[str, Any] = {
            "start": rs,
            "end": re_,
            "text": str(s["text"]),
            "fade_in": round(float(s.get("fade_in", FADE_IN)), 4),
            "fade_out": round(float(s.get("fade_out", FADE_OUT)), 4),
        }
        out.append(item)
    return out


def _scene_cache_key(
    scene: dict[str, Any],
    rel_subtitles: list[dict[str, Any]],
    out_size: tuple[int, int],
    fps: int,
    crf: int,
    with_subtitles: bool,
    art_paths: dict[str, str],
) -> str:
    visual_scene = {k: scene.get(k) for k in _VISUAL_SCENE_KEYS if scene.get(k) is not None}
    art_sig = {aid: Path(p).name for aid, p in sorted(art_paths.items())}
    payload = {
        "scene": visual_scene,
        "subtitles": rel_subtitles if with_subtitles else [],
        "out_size": list(out_size),
        "fps": fps,
        "crf": crf,
        "with_subtitles": with_subtitles,
        "art_sig": art_sig,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def _render_frame_chunk(args: tuple) -> list[tuple[bytes | None, bytes | None]]:
    """Worker function for ProcessPoolExecutor parallel frame synthesis (supports single-pass dual output)."""
    (
        scene, art_paths_str, out_size, fps, frame_indices,
        rel_subtitles, font_path_str, need_clean, need_sub,
        preloaded_arts, prev_last_bytes,
    ) = args
    if preloaded_arts is not None:
        art_sources = preloaded_arts
    elif _WORKER_ART_SOURCES:
        art_sources = _WORKER_ART_SOURCES
    else:
        art_sources = {aid: Image.open(p).convert("RGB") for aid, p in art_paths_str.items()}

    font_path = Path(font_path_str)
    dur = float(scene["duration_sec"])
    trans = str(scene.get("transition") or "hard_cut")
    dip_frames = max(1, int(round(0.35 * fps))) if trans == "dip_to_black" else 0
    dissolve_frames = max(1, int(round(0.45 * fps))) if (trans == "cross_dissolve" and prev_last_bytes is not None) else 0
    prev_img = Image.frombytes("RGB", out_size, prev_last_bytes) if dissolve_frames > 0 else None
    lock_accent = bool(scene.get("lock_accent_color", False))

    raw_pairs: list[tuple[bytes | None, bytes | None]] = []
    for lf in frame_indices:
        lt = lf / float(fps)
        active_sub = None
        scrim_t = 0.0
        if need_sub:
            for s in rel_subtitles:
                if float(s["start"]) <= lt <= float(s["end"]):
                    active_sub = str(s["text"])
                    fade_in_sec = max(1e-4, float(s.get("fade_in", FADE_IN)))
                    fade_out_sec = max(1e-4, float(s.get("fade_out", FADE_OUT)))
                    fade_in_t = min(1.0, (lt - float(s["start"])) / fade_in_sec)
                    fade_out_t = min(1.0, (float(s["end"]) - lt) / fade_out_sec)
                    scrim_t = max(0.0, min(fade_in_t, fade_out_t))
                    break

        base_frame = render_scene_frame(
            scene, art_sources, out_size, lt, dur, font_path,
            active_subtitle=None, scrim_alpha_t=0.0,
        )
        if dip_frames > 0 and lf < dip_frames:
            base_frame = ImageEnhance.Brightness(base_frame).enhance(lf / float(dip_frames))
        elif prev_img is not None and lf < dissolve_frames:
            base_frame = Image.blend(prev_img, base_frame, (lf + 1) / float(dissolve_frames + 1))

        clean_b = base_frame.tobytes() if need_clean else None
        if need_sub:
            if active_sub and scrim_t > 1e-4:
                sub_frame = composite_cinema_subtitle(base_frame, active_sub, scrim_t, font_path, lock_accent=lock_accent)
                sub_b = sub_frame.tobytes()
            else:
                sub_b = clean_b if clean_b is not None else base_frame.tobytes()
        else:
            sub_b = None
        raw_pairs.append((clean_b, sub_b))
    return raw_pairs


def _open_ffmpeg_pipe(out_mp4: Path, log_path: Path, out_size: tuple[int, int], fps: int, crf: int, preset: str):
    cmd = [
        "ffmpeg", "-y", "-nostdin", "-loglevel", "error",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{out_size[0]}x{out_size[1]}", "-r", str(fps),
        "-i", "-",
        "-an",
        "-c:v", "libx264", "-crf", str(crf), "-preset", preset,
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-video_track_timescale", str(fps * 1000),
        "-g", str(fps * 2),
        str(out_mp4),
    ]
    log_f = log_path.open("wb")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log_f)
    return proc, log_f


def _encode_scene_pair(
    scene: dict[str, Any],
    scene_subtitles: list[dict[str, Any]],
    art_paths_str: dict[str, str],
    out_size: tuple[int, int],
    fps: int,
    crf: int,
    preset: str,
    font_path: Path,
    need_sub: bool,
    need_clean: bool,
    cache_dir: Path,
    logs_dir: Path,
    workers: int,
    pool: ProcessPoolExecutor | None,
    preloaded_arts: dict[str, Image.Image],
    prev_last_bytes: bytes | None = None,
) -> tuple[Path | None, Path | None]:
    rel_subs = _to_relative_subtitles(scene, scene_subtitles)
    sub_mp4: Path | None = None
    clean_mp4: Path | None = None
    render_sub = False
    render_clean = False

    if need_sub:
        k_sub = _scene_cache_key(scene, rel_subs, out_size, fps, crf, True, art_paths_str)
        sub_mp4 = cache_dir / f"{scene['id']}_sub_{k_sub}.mp4"
        render_sub = not (sub_mp4.exists() and sub_mp4.stat().st_size > 1000)

    if need_clean:
        k_clean = _scene_cache_key(scene, rel_subs, out_size, fps, crf, False, art_paths_str)
        clean_mp4 = cache_dir / f"{scene['id']}_clean_{k_clean}.mp4"
        render_clean = not (clean_mp4.exists() and clean_mp4.stat().st_size > 1000)

    if not render_sub and not render_clean:
        return sub_mp4, clean_mp4

    n_frames = int(scene["frame_count"])
    use_pool = pool is not None and workers > 1 and n_frames >= 48
    # Small streaming chunks (8 frames ~ 49MB) keep memory low and prevent IPC MemoryError
    chunk_size = 8 if use_pool else max(1, min(16, n_frames))
    tasks = []
    for start_idx in range(0, n_frames, chunk_size):
        idxs = list(range(start_idx, min(n_frames, start_idx + chunk_size)))
        tasks.append((
            scene, art_paths_str, out_size, fps, idxs, rel_subs, str(font_path),
            render_clean, render_sub,
            None if use_pool else preloaded_arts,
            prev_last_bytes if start_idx == 0 or start_idx < fps else None,
        ))

    tmp_clean = (cache_dir / f".tmp_{clean_mp4.name}") if (render_clean and clean_mp4) else None
    tmp_sub = (cache_dir / f".tmp_{sub_mp4.name}") if (render_sub and sub_mp4) else None
    log_clean = (logs_dir / f"ffmpeg_{scene['id']}_clean.log")
    log_sub = (logs_dir / f"ffmpeg_{scene['id']}_sub.log")

    p_clean, f_clean = _open_ffmpeg_pipe(tmp_clean, log_clean, out_size, fps, crf, preset) if tmp_clean else (None, None)
    p_sub, f_sub = _open_ffmpeg_pipe(tmp_sub, log_sub, out_size, fps, crf, preset) if tmp_sub else (None, None)

    try:
        if use_pool and len(tasks) > 1:
            assert pool is not None
            # Stream in bounded batches of max `workers * 2` futures to avoid RAM spikes
            batch_limit = max(2, workers * 2)
            for b0 in range(0, len(tasks), batch_limit):
                batch_tasks = tasks[b0:b0 + batch_limit]
                futs = [pool.submit(_render_frame_chunk, t) for t in batch_tasks]
                for fut, t in zip(futs, batch_tasks):
                    try:
                        chunk_pairs = fut.result(timeout=120)
                    except FuturesTimeoutError:
                        seq_t = (*t[:9], preloaded_arts, t[10])
                        chunk_pairs = _render_frame_chunk(seq_t)
                    for cb, sb in chunk_pairs:
                        if p_clean and cb is not None:
                            assert p_clean.stdin is not None
                            p_clean.stdin.write(cb)
                        if p_sub and sb is not None:
                            assert p_sub.stdin is not None
                            p_sub.stdin.write(sb)
        else:
            for t in tasks:
                seq_t = (*t[:9], preloaded_arts, t[10])
                for cb, sb in _render_frame_chunk(seq_t):
                    if p_clean and cb is not None:
                        assert p_clean.stdin is not None
                        p_clean.stdin.write(cb)
                    if p_sub and sb is not None:
                        assert p_sub.stdin is not None
                        p_sub.stdin.write(sb)

        for p, lp in ((p_clean, log_clean), (p_sub, log_sub)):
            if p is not None:
                assert p.stdin is not None
                p.stdin.close()
                rc = p.wait(timeout=180)
                if rc != 0:
                    err = lp.read_text(encoding="utf-8", errors="ignore") if lp.exists() else ""
                    raise RuntimeError(f"FFmpeg scene encode failed ({rc}): {err}")
    except Exception:
        for p in (p_clean, p_sub):
            if p is not None:
                p.kill()
                p.wait(timeout=5)
        raise
    finally:
        for lf in (f_clean, f_sub):
            if lf is not None:
                lf.close()

    if tmp_clean and clean_mp4:
        _safe_replace(tmp_clean, clean_mp4)
    if tmp_sub and sub_mp4:
        _safe_replace(tmp_sub, sub_mp4)
    return sub_mp4, clean_mp4


def _concat_clips(clips: list[Path], out_mp4: Path, upscale_4k: bool = False, crf: int = 18) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    concat_txt = out_mp4.parent / f".concat_{out_mp4.stem}.txt"
    lines = [f"file '{c.resolve().as_posix()}'" for c in clips]
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp_out = out_mp4.with_suffix(".tmp.mp4")
    if upscale_4k:
        cmd = [
            "ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-vf", "scale=3840:2160:flags=lanczos",
            "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", "yuv420p",
            str(tmp_out),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c", "copy", str(tmp_out),
        ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
    concat_txt.unlink(missing_ok=True)
    return _safe_replace(tmp_out, out_mp4)


def render_video(
    project: dict[str, Any],
    timeline: dict[str, Any],
    root: Path,
    *,
    draft: bool = False,
    dual_master: bool = False,
    upscale_4k: bool = False,
    workers: int | None = None,
) -> dict[str, Any]:
    """Render silent video stream(s) in draft (1280x720@24fps) or master (1920x1080@30fps)."""
    out_size = (1280, 720) if draft else (1920, 1080)
    fps = 24 if draft else int(timeline.get("fps") or 30)
    crf = 21 if draft else 18
    preset = "veryfast" if draft else "medium"
    workers = min(2, max(1, workers or (os.cpu_count() or 2)))

    tl_fps = int(timeline.get("fps") or 30)
    scenes = []
    cum_frames = 0
    for s in timeline["scenes"]:
        sc = dict(s)
        if fps != tl_fps:
            target_end_frame = max(cum_frames + 1, int(round(float(sc["end_sec"]) * fps)))
            sc["frame_count"] = target_end_frame - cum_frames
            cum_frames = target_end_frame
        scenes.append(sc)

    art_paths_str = {}
    for art in project.get("artworks", []):
        p = Path(art["image_path"])
        if not p.is_absolute():
            p = root / p
        art_paths_str[str(art["id"])] = str(p.resolve())

    preloaded_arts = {aid: Image.open(p).convert("RGB") for aid, p in art_paths_str.items()}
    font_path = Path(project.get("output", {}).get("font_path") or find_system_serif_font())
    cache_dir = root / "build" / "cache_scenes"
    logs_dir = root / "build" / "logs"
    cache_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    all_subs = timeline.get("subtitles", [])
    sub_clips: list[Path] = []
    clean_clips: list[Path] = []

    use_mp = workers > 1 and any(int(sc["frame_count"]) >= 48 for sc in scenes)
    pool = ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(art_paths_str,)) if use_mp else None
    try:
        prev_last_clean: bytes | None = None
        for idx, sc in enumerate(scenes):
            sc_subs = [s for s in all_subs if s.get("scene_id") == sc["id"]]
            sub_p, clean_p = _encode_scene_pair(
                sc, sc_subs, art_paths_str, out_size, fps, crf, preset, font_path,
                True, dual_master, cache_dir, logs_dir, workers, pool, preloaded_arts, prev_last_clean,
            )
            if sub_p is not None:
                sub_clips.append(sub_p)
            if dual_master and clean_p is not None:
                clean_clips.append(clean_p)

            if idx + 1 < len(scenes) and scenes[idx + 1].get("transition") == "cross_dissolve":
                dur = float(sc["duration_sec"])
                lt = max(0.0, (int(sc["frame_count"]) - 1) / float(fps))
                prev_last_clean = render_scene_frame(sc, preloaded_arts, out_size, lt, dur, font_path).tobytes()
            else:
                prev_last_clean = None
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    build_dir = root / "build"
    lang = str(project.get("language") or "ko")
    sub_video = _concat_clips(sub_clips, build_dir / f"video_{'draft' if draft else lang}.mp4", upscale_4k=(upscale_4k and not draft), crf=crf)
    res: dict[str, Any] = {"ok": True, "draft": draft, "fps": fps, "dimensions": list(out_size), "video_path": str(sub_video)}
    if dual_master and clean_clips:
        clean_video = _concat_clips(clean_clips, build_dir / "clean_video_only.mp4", upscale_4k=(upscale_4k and not draft), crf=crf)
        res["clean_video_path"] = str(clean_video)
    return res
