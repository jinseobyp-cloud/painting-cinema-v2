"""Jitter-free 16:9 Full-Bleed Cinema Motion Engine (pure Pillow AFFINE + BICUBIC)."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

from core_utils import (
    apply_censor_regions,
    apply_gallery_grade,
    apply_multi_spotlight,
    apply_soft_spotlight,
    color_guard_cinema,
    find_system_serif_font,
    strip_rights_parentheses,
)

_SOURCE_LUMA_CACHE: dict[int, float] = {}
_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
_SCRIM_CACHE: dict[tuple[int, int, int], Image.Image] = {}
_SUB_OVERLAY_CACHE: dict[tuple, Image.Image] = {}
_CENSOR_CACHE: dict[tuple[int, str], Image.Image] = {}


def _get_font(font_path: Path, size: int) -> ImageFont.FreeTypeFont:
    k = (str(font_path), int(size))
    if k not in _FONT_CACHE:
        _FONT_CACHE[k] = ImageFont.truetype(str(font_path), int(size))
    return _FONT_CACHE[k]


def _get_source_mean_luma(src: Image.Image) -> float:
    key = id(src)
    if key not in _SOURCE_LUMA_CACHE:
        thumb = src.resize((128, 128), Image.Resampling.BILINEAR).convert("L")
        _SOURCE_LUMA_CACHE[key] = float(ImageStat.Stat(thumb).mean[0])
    return _SOURCE_LUMA_CACHE[key]


MAX_ZOOM_SCALE = 2.2
_TAG_TOKEN_RE = re.compile(r"(\[(?:gold|red|blue)\]|\[/(?:gold|red|blue)\])")


def ease_cubic_in_out(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return 4.0 * t * t * t if t < 0.5 else 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def ease_sine_in_out(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return -(math.cos(math.pi * t) - 1.0) / 2.0


def _apply_easing(t: float, easing: str = "cubic_in_out") -> float:
    if easing == "sine_in_out":
        return ease_sine_in_out(t)
    return ease_cubic_in_out(t)


def compute_smart_zoom_roi(
    roi: dict[str, Any] | None,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    max_zoom: float = MAX_ZOOM_SCALE,
) -> tuple[float, float, float, float, float]:
    """Compute 16:9 normalized crop (x0, y0, x1, y1) clamped to <= max_zoom (Smart Zoom Guard)."""
    r = roi or {}
    cx = float(r.get("cx", 0.5))
    cy = float(r.get("cy", 0.5))
    vw = float(r.get("vw", 0.75))

    min_vw = float(out_w) / (max(1.0, float(src_w)) * max(1.0, float(max_zoom)))
    clamped_vw = max(min_vw, min(1.0, vw))
    target_ar = float(out_w) / float(out_h)
    src_ar = float(src_w) / float(src_h)
    vh = clamped_vw * (src_ar / target_ar)

    if vh > 1.0:
        vh = 1.0
        clamped_vw = min(1.0, vh * (target_ar / src_ar))

    x0 = max(0.0, min(1.0 - clamped_vw, cx - clamped_vw / 2.0))
    y0 = max(0.0, min(1.0 - vh, cy - vh / 2.0))
    eff_zoom = float(out_w) / max(1.0, clamped_vw * float(src_w))
    return x0, y0, x0 + clamped_vw, y0 + vh, eff_zoom


def affine_crop_frame(
    source: Image.Image,
    rect: tuple[float, float, float, float],
    out_size: tuple[int, int],
) -> Image.Image:
    """Zero-jitter subpixel float-box LANCZOS resize eliminating shimmer & integer jitter."""
    out_w, out_h = out_size
    sw, sh = source.size
    x0, y0, x1, y1 = rect
    box = (
        float(max(0.0, x0 * sw)),
        float(max(0.0, y0 * sh)),
        float(min(float(sw), x1 * sw)),
        float(min(float(sh), y1 * sh)),
    )
    return source.resize((out_w, out_h), resample=Image.Resampling.LANCZOS, box=box)


def _interpolate_rect(
    r0: tuple[float, float, float, float],
    r1: tuple[float, float, float, float],
    t: float,
) -> tuple[float, float, float, float]:
    return (
        r0[0] + (r1[0] - r0[0]) * t,
        r0[1] + (r1[1] - r0[1]) * t,
        r0[2] + (r1[2] - r0[2]) * t,
        r0[3] + (r1[3] - r0[3]) * t,
    )


def _render_full_canvas_breathe(
    source: Image.Image,
    out_size: tuple[int, int],
    t_norm: float,
    bg_hex: str = "#0B0B0D",
    zoom_from: float = 1.00,
    zoom_to: float = 1.03,
) -> Image.Image:
    """Contain full artwork on deep velvet #0B0B0D with subtle 1.00->1.03 breathe zoom and soft vignette."""
    out_w, out_h = out_size
    bg_rgb = tuple(int(bg_hex.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    canvas = Image.new("RGB", (out_w, out_h), bg_rgb)

    pad_w = int(round(out_w * 0.90))
    pad_h = int(round(out_h * 0.88))
    sw, sh = source.size
    base_scale = min(pad_w / float(sw), pad_h / float(sh))
    eased = ease_sine_in_out(t_norm)
    z = zoom_from + (zoom_to - zoom_from) * eased
    pw = max(1, int(round(sw * base_scale * z)))
    ph = max(1, int(round(sh * base_scale * z)))
    art = source.resize((pw, ph), Image.Resampling.LANCZOS)

    # Crop centered if zoom > contain box
    px = (out_w - pw) // 2
    py = (out_h - ph) // 2
    canvas.paste(art, (px, py))

    # Subtle radial vignette on velvet canvas (softened >= 30%)
    vign = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
    vdraw = ImageDraw.Draw(vign)
    vdraw.rectangle((0, 0, out_w, out_h), outline=(0, 0, 0, 55), width=max(6, out_w // 56))
    vign = vign.filter(ImageFilter.GaussianBlur(radius=max(12, out_w // 40)))
    out_rgba = canvas.convert("RGBA")
    out_rgba.alpha_composite(vign)
    return out_rgba.convert("RGB")


def _render_diptych_cinema(
    left_src: Image.Image,
    right_src: Image.Image,
    out_size: tuple[int, int],
    active_side: str = "both",
    t_norm: float = 0.0,
) -> Image.Image:
    """Theater-style side-by-side comparison without rectangular boxes."""
    out_w, out_h = out_size
    canvas = Image.new("RGB", (out_w, out_h), (11, 11, 13))
    slot_w = int(round(out_w * 0.43))
    slot_h = int(round(out_h * 0.76))
    gap = int(round(out_w * 0.04))
    left_cx = out_w // 2 - gap // 2 - slot_w // 2
    right_cx = out_w // 2 + gap // 2 + slot_w // 2
    cy = out_h // 2

    z = 1.0 + 0.02 * ease_sine_in_out(t_norm)
    for side, src, scx in (("left", left_src, left_cx), ("right", right_src, right_cx)):
        sw, sh = src.size
        scale = min(slot_w / float(sw), slot_h / float(sh)) * z
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        art = src.resize((nw, nh), Image.Resampling.LANCZOS)
        if active_side in ("left", "right") and side != active_side:
            art = ImageEnhance.Brightness(art).enhance(0.42)
        canvas.paste(art, (scx - nw // 2, cy - nh // 2))
    return canvas


def _render_literary_intertitle(
    scene: dict[str, Any],
    out_size: tuple[int, int],
    t_norm: float,
    font_path: Path,
    art_sources: dict[str, Image.Image],
) -> Image.Image:
    """Render chapter intertitle or 3-line serif ending plaque (#F7F5F0 or #0B0B0D)."""
    out_w, out_h = out_size
    bg_hex = str(scene.get("bg_color") or ("#F7F5F0" if scene.get("plaque_lines") else "#0B0B0D"))
    bg_rgb = tuple(int(bg_hex.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
    is_light = sum(bg_rgb) > 380
    fg_main = (30, 29, 27) if is_light else (244, 240, 232)
    fg_sub = (85, 82, 76) if is_light else (182, 176, 166)

    canvas = Image.new("RGB", (out_w, out_h), bg_rgb)
    draw = ImageDraw.Draw(canvas)
    scale = out_h / 1080.0

    plaque_lines = [strip_rights_parentheses(str(x)) for x in (scene.get("plaque_lines") or []) if str(x).strip()][:3]
    if plaque_lines:
        art_id = str(scene.get("artwork_id") or "")
        src = art_sources.get(art_id) or next(iter(art_sources.values()), None)
        if src is not None:
            box_w, box_h = int(round(out_w * 0.62)), int(round(out_h * 0.56))
            sw, sh = src.size
            sc = min(box_w / float(sw), box_h / float(sh))
            nw, nh = max(1, int(round(sw * sc))), max(1, int(round(sh * sc)))
            art = src.resize((nw, nh), Image.Resampling.LANCZOS)
            ax, ay = (out_w - nw) // 2, int(round(out_h * 0.10)) + (box_h - nh) // 2
            canvas.paste(art, (ax, ay))

        y_cursor = int(round(out_h * 0.70))
        sizes = [int(round(36 * scale)), int(round(31 * scale)), int(round(26 * scale))]
        cols = [fg_main, fg_sub, fg_sub]
        for idx, line in enumerate(plaque_lines):
            f = ImageFont.truetype(str(font_path), max(12, sizes[idx]))
            lw = f.getlength(line)
            draw.text(((out_w - lw) / 2.0, y_cursor), line, font=f, fill=cols[idx])
            y_cursor += int(round(sizes[idx] * 1.40))
    else:
        title = strip_rights_parentheses(str(scene.get("intertitle_text") or scene.get("title") or ""))
        sub = strip_rights_parentheses(str(scene.get("intertitle_sub") or ""))
        f_main = ImageFont.truetype(str(font_path), max(16, int(round(52 * scale))))
        f_sub = ImageFont.truetype(str(font_path), max(12, int(round(28 * scale))))
        lw = f_main.getlength(title)
        draw.text(((out_w - lw) / 2.0, out_h * 0.44), title, font=f_main, fill=fg_main)
        if sub:
            sw_t = f_sub.getlength(sub)
            draw.text(((out_w - sw_t) / 2.0, out_h * 0.54), sub, font=f_sub, fill=fg_sub)

    # Fade in / hold / fade out
    fade = 1.0
    if t_norm < 0.15:
        fade = t_norm / 0.15
    elif t_norm > 0.85:
        fade = (1.0 - t_norm) / 0.15
    fade = max(0.0, min(1.0, fade))
    if fade < 0.999:
        canvas = ImageEnhance.Brightness(canvas).enhance(fade)
    return canvas


def _parse_colored_tokens(text: str, bg_rgb: tuple[float, float, float], lock_accent: bool) -> list[tuple[str, str]]:
    """Parse [gold]...[/gold], [red]...[/red], [blue]...[/blue] into (word_or_seg, hex_color) spans."""
    current_tag = "white"
    spans: list[tuple[str, str]] = []
    for part in _TAG_TOKEN_RE.split(text):
        if not part:
            continue
        if part in ("[gold]", "[red]", "[blue]"):
            current_tag = part[1:-1]
            continue
        if part in ("[/gold]", "[/red]", "[/blue]"):
            current_tag = "white"
            continue
        if current_tag == "white":
            spans.append((part, "#FAF8F2"))
        else:
            _, hex_col = color_guard_cinema(bg_rgb, current_tag, lock_accent=lock_accent)
            spans.append((part, hex_col))
    return spans


def _wrap_spans_to_2lines(
    spans: list[tuple[str, str]],
    font: ImageFont.FreeTypeFont,
    max_width_px: float,
) -> list[list[tuple[str, str]]]:
    """Word-wrap colored spans using font.getlength() into at most 2 balanced lines."""
    plain = "".join(t for t, _ in spans)
    if "\n" in plain:
        raw_lines = [ln for ln in plain.split("\n")[:2]]
        # Map colors back per character index
        char_cols: list[str] = []
        for seg, col in spans:
            for ch in seg:
                if ch != "\n":
                    char_cols.append(col)
        lines: list[list[tuple[str, str]]] = []
        idx = 0
        for ln in raw_lines:
            ln_spans: list[tuple[str, str]] = []
            for ch in ln:
                c = char_cols[idx] if idx < len(char_cols) else "#F7F4EC"
                idx += 1
                if ln_spans and ln_spans[-1][1] == c:
                    ln_spans[-1] = (ln_spans[-1][0] + ch, c)
                else:
                    ln_spans.append((ch, c))
            lines.append(ln_spans)
        return lines

    if font.getlength(plain) <= max_width_px:
        return [spans]

    # Split at space/eojeol nearest midpoint
    words = plain.split(" ")
    if len(words) >= 2:
        best_split = len(words) // 2
        best_diff = 1e9
        for k in range(1, len(words)):
            l1 = " ".join(words[:k])
            l2 = " ".join(words[k:])
            diff = abs(font.getlength(l1) - font.getlength(l2))
            if font.getlength(l1) <= max_width_px and font.getlength(l2) <= max_width_px and diff < best_diff:
                best_diff = diff
                best_split = k
        raw_lines = [" ".join(words[:best_split]), " ".join(words[best_split:])]
    else:
        mid = len(plain) // 2
        raw_lines = [plain[:mid], plain[mid:]]

    char_cols = []
    for seg, col in spans:
        for ch in seg:
            char_cols.append(col)
    lines = []
    idx = 0
    for ln in raw_lines[:2]:
        ln_spans: list[tuple[str, str]] = []
        for ch in ln:
            c = char_cols[idx] if idx < len(char_cols) else "#F7F4EC"
            idx += 1
            if ln_spans and ln_spans[-1][1] == c:
                ln_spans[-1] = (ln_spans[-1][0] + ch, c)
            else:
                ln_spans.append((ch, c))
        if idx < len(char_cols) and plain[idx:idx+1] == " ":
            idx += 1
        lines.append(ln_spans)
    return lines


def composite_cinema_subtitle(
    frame_rgb: Image.Image,
    subtitle_text: str | None,
    scrim_alpha_t: float,
    font_path: Path,
    lock_accent: bool = False,
) -> Image.Image:
    """Apply borderless bottom linear scrim (#0A0A0C 0->205) ONLY when subtitle is active + 2-pass shadow serif text."""
    if not subtitle_text or scrim_alpha_t <= 1e-4:
        return frame_rgb

    out_w, out_h = frame_rgb.size
    scale = out_h / 1080.0
    grad_y0 = int(round(out_h * 0.72))
    grad_h = out_h - grad_y0

    rgba = frame_rgb.convert("RGBA")
    max_a_int = int(round(205.0 * max(0.0, min(1.0, float(scrim_alpha_t)))))
    scrim_key = (out_w, grad_h, max_a_int)
    grad = _SCRIM_CACHE.get(scrim_key)
    if grad is None:
        grad = Image.new("RGBA", (1, grad_h), (0, 0, 0, 0))
        px = grad.load()
        for gy in range(grad_h):
            a = int(round(max_a_int * (gy / float(max(1, grad_h - 1)))))
            px[0, gy] = (10, 10, 12, a)
        grad = grad.resize((out_w, grad_h), Image.Resampling.NEAREST)
        if len(_SCRIM_CACHE) > 32:
            _SCRIM_CACHE.clear()
        _SCRIM_CACHE[scrim_key] = grad
    rgba.alpha_composite(grad, (0, grad_y0))

    # Measure bottom region RGB for color_guard_cinema
    bot_stat = ImageStat.Stat(frame_rgb.crop((int(out_w * 0.14), grad_y0, int(out_w * 0.86), out_h)))
    bg_rgb = (float(bot_stat.mean[0]), float(bot_stat.mean[1]), float(bot_stat.mean[2]))

    a_text = int(round(255 * max(0.0, min(1.0, scrim_alpha_t))))
    ov_key = (out_w, out_h, subtitle_text, str(font_path), lock_accent, a_text, int(bg_rgb[0] // 8), int(bg_rgb[1] // 8), int(bg_rgb[2] // 8))
    combined_overlay = _SUB_OVERLAY_CACHE.get(ov_key)
    if combined_overlay is None:
        font_px = max(16, int(round(46 * scale)))
        font = _get_font(font_path, font_px)
        max_w_px = out_w * 0.72  # 14% margins on each side
        spans = _parse_colored_tokens(strip_rights_parentheses(subtitle_text), bg_rgb, lock_accent=lock_accent)
        lines = _wrap_spans_to_2lines(spans, font, max_w_px)

        text_layer = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        shadow_layer = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        tdraw = ImageDraw.Draw(text_layer)

        line_h = int(round(font_px * 1.38))
        total_h = line_h * len(lines)
        y_start = int(round(out_h * 0.91)) - total_h
        stroke_px = max(1, int(round(2.2 * scale)))

        for lidx, ln_spans in enumerate(lines):
            plain_ln = "".join(t for t, _ in ln_spans)
            x_cursor = (out_w - font.getlength(plain_ln)) / 2.0
            y_pos = y_start + lidx * line_h
            sx_off = max(1, int(round(2 * scale)))
            sy_off = max(1, int(round(3 * scale)))
            for seg, hex_col in ln_spans:
                rgb = tuple(int(hex_col.lstrip("#")[i:i+2], 16) for i in (0, 2, 4))
                sdraw.text((x_cursor + sx_off, y_pos + sy_off), seg, font=font, fill=(0, 0, 0, int(round(195 * scrim_alpha_t))))
                tdraw.text((x_cursor, y_pos), seg, font=font, fill=rgb + (a_text,), stroke_width=stroke_px, stroke_fill=(0, 0, 0, a_text))
                x_cursor += font.getlength(seg)

        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=min(2.0, max(0.8, 1.5 * scale))))
        shadow_layer.alpha_composite(text_layer)
        combined_overlay = shadow_layer
        if len(_SUB_OVERLAY_CACHE) > 32:
            _SUB_OVERLAY_CACHE.clear()
        _SUB_OVERLAY_CACHE[ov_key] = combined_overlay

    rgba.alpha_composite(combined_overlay)
    return rgba.convert("RGB")


def render_scene_frame(
    scene: dict[str, Any],
    art_sources: dict[str, Image.Image],
    out_size: tuple[int, int],
    local_time: float,
    scene_duration: float,
    font_path: Path,
    active_subtitle: str | None = None,
    scrim_alpha_t: float = 0.0,
) -> Image.Image:
    """Render a single 16:9 frame for any of the 8 dedicated painting cinema shots."""
    t_norm = max(0.0, min(1.0, local_time / max(1e-4, scene_duration)))
    shot_type = str(scene.get("shot_type") or "slow_push_in")
    easing = str(scene.get("easing") or "cubic_in_out")
    eased = _apply_easing(t_norm, easing)
    out_w, out_h = out_size

    if shot_type == "literary_intertitle":
        return _render_literary_intertitle(scene, out_size, t_norm, font_path, art_sources)

    art_id = str(scene.get("artwork_id") or "")
    src = art_sources.get(art_id) or next(iter(art_sources.values()))
    src_luma = _get_source_mean_luma(src)
    censor = scene.get("censor_regions")
    if censor:
        ckey = (id(src), repr(censor))
        if ckey not in _CENSOR_CACHE:
            _CENSOR_CACHE[ckey] = apply_censor_regions(src, censor)
        src = _CENSOR_CACHE[ckey]

    if shot_type == "diptych_cinema":
        left_src = art_sources.get(str(scene.get("left_artwork_id") or art_id), src)
        right_src = art_sources.get(str(scene.get("right_artwork_id") or art_id), src)
        frame = _render_diptych_cinema(left_src, right_src, out_size, active_side=str(scene.get("active_side") or "both"), t_norm=t_norm)
        frame = apply_gallery_grade(frame, gamma_lift=scene.get("gamma_lift", "auto"), source_mean_luma=src_luma)
    elif shot_type == "full_canvas_breathe":
        frame = _render_full_canvas_breathe(
            src, out_size, t_norm,
            bg_hex=str(scene.get("bg_color") or "#0B0B0D"),
            zoom_from=float(scene.get("zoom_from", 1.00)),
            zoom_to=float(scene.get("zoom_to", 1.03)),
        )
        frame = apply_gallery_grade(frame, gamma_lift=scene.get("gamma_lift", "auto"), source_mean_luma=src_luma)
    else:
        sw, sh = src.size
        if shot_type == "vertical_tilt":
            vw = 1.0
            start_cy = float((scene.get("start_roi") or {}).get("cy", 0.25))
            end_cy = float((scene.get("end_roi") or {}).get("cy", 0.75))
            r0 = compute_smart_zoom_roi({"vw": vw, "cx": 0.5, "cy": start_cy}, sw, sh, out_w, out_h)[:4]
            r1 = compute_smart_zoom_roi({"vw": vw, "cx": 0.5, "cy": end_cy}, sw, sh, out_w, out_h)[:4]
        elif shot_type == "pan_traverse":
            vw = float((scene.get("start_roi") or {}).get("vw", 0.58))
            scx = float((scene.get("start_roi") or {}).get("cx", 0.30))
            ecx = float((scene.get("end_roi") or {}).get("cx", 0.70))
            cy = float((scene.get("start_roi") or {}).get("cy", 0.50))
            r0 = compute_smart_zoom_roi({"vw": vw, "cx": scx, "cy": cy}, sw, sh, out_w, out_h)[:4]
            r1 = compute_smart_zoom_roi({"vw": vw, "cx": ecx, "cy": cy}, sw, sh, out_w, out_h)[:4]
        elif shot_type == "cold_open_macro":
            s_roi = scene.get("start_roi") or {"vw": 0.48, "cx": 0.5, "cy": 0.5}
            e_roi = scene.get("end_roi") or {"vw": float(s_roi.get("vw", 0.48)) * 0.94, "cx": float(s_roi.get("cx", 0.5)) + 0.02, "cy": float(s_roi.get("cy", 0.5))}
            r0 = compute_smart_zoom_roi(s_roi, sw, sh, out_w, out_h)[:4]
            r1 = compute_smart_zoom_roi(e_roi, sw, sh, out_w, out_h)[:4]
        else:
            # slow_push_in, slow_pull_out, focus_reveal
            s_roi = scene.get("start_roi") or {"vw": 0.85, "cx": 0.5, "cy": 0.5}
            e_roi = scene.get("end_roi") or (s_roi if shot_type == "focus_reveal" else {"vw": max(0.46, float(s_roi.get("vw", 0.85)) * 0.85), "cx": s_roi.get("cx", 0.5), "cy": s_roi.get("cy", 0.5)})
            r0 = compute_smart_zoom_roi(s_roi, sw, sh, out_w, out_h)[:4]
            r1 = compute_smart_zoom_roi(e_roi, sw, sh, out_w, out_h)[:4]

        rect = _interpolate_rect(r0, r1, eased)
        frame = affine_crop_frame(src, rect, out_size)
        frame = apply_gallery_grade(frame, gamma_lift=scene.get("gamma_lift", "auto"), source_mean_luma=src_luma)

        exp_lift = float(scene.get("exposure_lift", 1.0))
        if abs(exp_lift - 1.0) > 1e-3:
            frame = ImageEnhance.Brightness(frame).enhance(max(0.5, min(1.35, exp_lift)))

        if shot_type == "focus_reveal" and (isinstance(scene.get("spotlights"), list) or isinstance(scene.get("spotlight"), dict)):
            spots_raw = scene.get("spotlights") if isinstance(scene.get("spotlights"), list) else [scene["spotlight"]]
            sp0 = spots_raw[0] if spots_raw and isinstance(spots_raw[0], dict) else {}
            delay = float(scene.get("spotlight_delay_sec", sp0.get("delay_sec", 0.5)))
            fade_in = max(0.1, float(scene.get("spotlight_fade_in_sec", sp0.get("fade_in_sec", 0.7))))
            intensity = max(0.0, min(1.0, (local_time - delay) / fade_in))
            mapped_spots: list[tuple[float, float, float]] = []
            for sp in spots_raw:
                if not isinstance(sp, dict):
                    continue
                sx = float(sp.get("x", sp.get("cx", 0.5)))
                sy = float(sp.get("y", sp.get("cy", 0.5)))
                sr = float(sp.get("r", sp.get("radius_ratio", 0.14)))
                fx = (sx - rect[0]) / max(1e-6, rect[2] - rect[0])
                fy = (sy - rect[1]) / max(1e-6, rect[3] - rect[1])
                fr = sr / max(1e-6, rect[2] - rect[0])
                mapped_spots.append((fx, fy, fr))
            frame = apply_multi_spotlight(
                frame, mapped_spots, intensity,
                dim_alpha=float(scene.get("dim_alpha", sp0.get("dim_alpha", 0.48))),
                spot_gamma=float(scene.get("spot_gamma", sp0.get("spot_gamma", 0.72))),
                inner_brightness=float(scene.get("inner_brightness", sp0.get("inner_brightness", 1.15))),
                inner_contrast=float(scene.get("inner_contrast", sp0.get("inner_contrast", 1.12))),
                halogen_tint=float(scene.get("halogen_tint", sp0.get("halogen_tint", 0.07))),
                feather_ratio=float(scene.get("feather_ratio", sp0.get("feather_ratio", 0.35))),
            )

    if active_subtitle:
        frame = composite_cinema_subtitle(
            frame, active_subtitle, scrim_alpha_t, font_path,
            lock_accent=bool(scene.get("lock_accent_color", False)),
        )
    return frame
