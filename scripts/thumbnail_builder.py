"""Cinema Thumbnail Builder (16:9 1280x720 landscape_art & multi_collage)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from core_utils import _safe_replace, apply_gallery_grade, apply_soft_spotlight, find_system_serif_font, strip_rights_parentheses


def build_thumbnail(
    project: dict[str, Any],
    root: Path,
    out_jpg: Path | str,
) -> Path:
    """Render 1280x720 cinema thumbnail in landscape_art or multi_collage mode."""
    cfg = project.get("thumbnail") or {}
    mode = str(cfg.get("mode") or "landscape_art")
    tw, th = 1280, 720
    artworks = project.get("artworks") or []
    font_path = Path(project.get("output", {}).get("font_path") or find_system_serif_font())

    if mode == "multi_collage" and len(artworks) >= 2:
        picked = artworks[:4]
        cols = len(picked)
        canvas = Image.new("RGB", (tw, th), (11, 11, 13))
        slot_w = tw // cols
        for idx, art in enumerate(picked):
            p = Path(art["image_path"])
            if not p.is_absolute():
                p = root / p
            with Image.open(p) as im:
                src = im.convert("RGB")
                sc = max(slot_w / float(src.width), th / float(src.height))
                nw, nh = max(1, int(round(src.width * sc))), max(1, int(round(src.height * sc)))
                rs = src.resize((nw, nh), Image.Resampling.LANCZOS)
                cx0 = max(0, (nw - slot_w) // 2)
                cy0 = max(0, (nh - th) // 2)
                crop = rs.crop((cx0, cy0, cx0 + slot_w, cy0 + th))
                canvas.paste(crop, (idx * slot_w, 0))
    else:
        art = artworks[0]
        p = Path(art["image_path"])
        if not p.is_absolute():
            p = root / p
        with Image.open(p) as im:
            src = im.convert("RGB")
            crop_roi = cfg.get("crop_roi")
            if isinstance(crop_roi, dict):
                vw = max(0.2, min(1.0, float(crop_roi.get("vw", 0.85))))
                cx = float(crop_roi.get("cx", 0.5))
                cy = float(crop_roi.get("cy", 0.5))
                target_ar = tw / float(th)
                src_ar = src.width / float(src.height)
                vh = vw * (src_ar / target_ar)
                if vh > 1.0:
                    vh = 1.0
                    vw = min(1.0, vh * (target_ar / src_ar))
                x0 = max(0.0, min(1.0 - vw, cx - vw / 2.0))
                y0 = max(0.0, min(1.0 - vh, cy - vh / 2.0))
                px0, py0 = int(round(x0 * src.width)), int(round(y0 * src.height))
                px1, py1 = int(round((x0 + vw) * src.width)), int(round((y0 + vh) * src.height))
                canvas = src.crop((px0, py0, px1, py1)).resize((tw, th), Image.Resampling.LANCZOS)
            else:
                sc = max(tw / float(src.width), th / float(src.height))
                nw, nh = max(1, int(round(src.width * sc))), max(1, int(round(src.height * sc)))
                rs = src.resize((nw, nh), Image.Resampling.LANCZOS)
                cx0 = max(0, (nw - tw) // 2)
                cy0 = max(0, (nh - th) // 2)
                canvas = rs.crop((cx0, cy0, cx0 + tw, cy0 + th))

        canvas = apply_gallery_grade(canvas, gamma_lift=cfg.get("gamma_lift", "auto"))
        bri = float(cfg.get("brightness", 1.0))
        con = float(cfg.get("contrast", 1.0))
        if abs(bri - 1.0) > 1e-3:
            canvas = ImageEnhance.Brightness(canvas).enhance(bri)
        if abs(con - 1.0) > 1e-3:
            canvas = ImageEnhance.Contrast(canvas).enhance(con)

        sp = cfg.get("spotlight")
        if isinstance(sp, dict):
            canvas = apply_soft_spotlight(
                canvas,
                float(sp.get("x", 0.65)),
                float(sp.get("y", 0.45)),
                float(sp.get("r", 0.22)),
                1.0,
                dim_alpha=float(sp.get("dim_alpha", 0.48)),
                spot_gamma=float(sp.get("spot_gamma", 0.72)),
                inner_brightness=float(sp.get("inner_brightness", 1.15)),
                inner_contrast=float(sp.get("inner_contrast", 1.12)),
                halogen_tint=float(sp.get("halogen_tint", 0.07)),
            )

    # Left-side or right-side dark linear gradient for 2-line paradox copy
    side = str(cfg.get("gradient_side") or "left")
    rgba = canvas.convert("RGBA")
    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    gpx = grad.load()
    for gx in range(tw):
        frac = (1.0 - gx / float(tw * 0.62)) if side == "left" else ((gx - tw * 0.38) / float(tw * 0.62))
        frac = max(0.0, min(1.0, frac))
        a = int(round(220 * (frac ** 1.2)))
        for gy in range(th):
            gpx[gx, gy] = (10, 10, 12, a)
    rgba.alpha_composite(grad)

    copy_lines = [strip_rights_parentheses(str(ln)) for ln in (cfg.get("copy_lines") or [project.get("title", "")] )][:2]
    badge_txt = strip_rights_parentheses(str(cfg.get("badge") or "")).strip()
    font_badge = ImageFont.truetype(str(font_path), 28)
    font_main = ImageFont.truetype(str(font_path), 58)
    font_accent = ImageFont.truetype(str(font_path), 58)
    draw = ImageDraw.Draw(rgba)
    x_pad = 68 if side == "left" else int(tw * 0.44)
    y_cursor = int(th * 0.36)
    if badge_txt:
        draw.text((x_pad, y_cursor - 52), badge_txt, font=font_badge, fill=(255, 210, 87, 255), stroke_width=2, stroke_fill=(0, 0, 0, 220))
    for lidx, line in enumerate(copy_lines):
        col = (255, 210, 87, 255) if lidx == 1 else (250, 248, 242, 255)
        f = font_accent if lidx == 1 else font_main
        draw.text((x_pad, y_cursor), line, font=f, fill=col, stroke_width=2, stroke_fill=(0, 0, 0, 220))
        y_cursor += 82

    out_p = Path(out_jpg)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_suffix(".tmp.jpg")
    rgba.convert("RGB").save(tmp_p, format="JPEG", quality=94, subsampling=0)
    return _safe_replace(tmp_p, out_p)
