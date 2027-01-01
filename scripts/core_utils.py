"""Core utilities for painting-cinema-v1 (pure Pillow + fonttools + stdlib)."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from pathlib import Path
from typing import Iterable

from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageEnhance, ImageFilter


_RIGHTS_PAREN_RE = re.compile(
    r"\s*\(\s*(?:Public\s*Domain|PD|CC0(?:\s*1\.0)?|Wikimedia\s*Commons|No\s*Known\s*Copyright|Explicit[- ]License)\s*\)",
    re.IGNORECASE,
)

FORBIDDEN_BGM_TAGS = frozenset({
    "trap", "hiphop", "hip_hop", "hiphop_808", "808", "rap", "boom_bap",
    "drill", "lofi", "lo_fi", "edm_drop", "edm", "glitch_synth", "synth",
    "cyberpunk", "electronic", "drum", "drums", "drum_beat", "beat", "beats",
    "hihat", "hi_hat", "snare", "percussion", "heavy_percussion", "pop", "rock",
    "horror", "thriller", "dissonant", "dissonant_drone",
    "dark_drone", "ominous_drone", "siren", "suspense", "tension_strings",
    "scary", "terror",
})

FORBIDDEN_META_TERMS = (
    "걸작", "명작", "대작", "전설", "위대한", "놀라운", "천재적", "숨겨진 비밀", "충격적인",
)


def _safe_replace(src: Path | str, dst: Path | str, retries: int = 8, delay_sec: float = 0.25) -> Path:
    """Atomically replace dst with src, retrying on Windows/OneDrive file locks."""
    src_p, dst_p = Path(src), Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            os.replace(src_p, dst_p)
            return dst_p
        except PermissionError as exc:
            last_exc = exc
            time.sleep(delay_sec * (attempt + 1))
        except OSError as exc:
            last_exc = exc
            time.sleep(delay_sec)
    shutil.copy2(src_p, dst_p)
    src_p.unlink(missing_ok=True)
    if last_exc and not dst_p.exists():
        raise last_exc
    return dst_p


def sha256_file(path: Path | str) -> str:
    """Return hex SHA-256 of a file."""
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_rights_parentheses(text: str) -> str:
    """Remove legal/rights parentheticals like (Public Domain), (CC0), (PD), (Wikimedia Commons)."""
    cleaned = _RIGHTS_PAREN_RE.sub("", str(text or ""))
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def _relative_luminance(rgb: tuple[float, float, float]) -> float:
    def _lin(c: float) -> float:
        v = max(0.0, min(1.0, c / 255.0))
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def wcag_contrast_ratio(rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> float:
    """Compute WCAG 2.1 contrast ratio between two RGB colors."""
    l1, l2 = _relative_luminance(rgb1), _relative_luminance(rgb2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def color_guard_cinema(
    bg_rgb: tuple[float, float, float],
    accent_token: str,
    lock_accent: bool = False,
) -> tuple[str, str]:
    """Guard [red] against red-dominant backgrounds by substituting [gold] (#FFC947)."""
    palette = {
        "gold": "#FFD257",
        "red": "#FF6B63",
        "blue": "#7EC8FF",
    }
    tok = str(accent_token or "gold").strip().lower()
    r, g, b = bg_rgb
    if tok == "red" and not lock_accent and (r > g + 25.0 and r > b + 25.0):
        tok = "gold"
    hex_col = palette.get(tok, "#FFD257")
    return tok, hex_col


def find_system_serif_font() -> Path:
    """Discover bundled NotoSerifKR-SemiBold.ttf first, then system serif fonts."""
    skill_fonts = Path(__file__).resolve().parents[1] / "assets" / "fonts"
    candidates = [
        skill_fonts / "NotoSerifKR-SemiBold.ttf",
        skill_fonts / "NotoSerifKR-Bold.ttf",
        Path(r"C:\Windows\Fonts\batang.ttc"),
        Path(r"C:\Windows\Fonts\georgia.ttf"),
        Path(r"C:\Windows\Fonts\times.ttf"),
        Path("/System/Library/Fonts/AppleMyungjo.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf"),
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.insert(2, Path(local_app) / "Microsoft" / "Windows" / "Fonts" / "NotoSerifKR-SemiBold.ttf")
        candidates.insert(3, Path(local_app) / "Microsoft" / "Windows" / "Fonts" / "NotoSerifKR-SemiBold.otf")
        candidates.insert(4, Path(local_app) / "Microsoft" / "Windows" / "Fonts" / "MaruBuri-SemiBold.ttf")
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError("No system serif font found.")


def check_glyph_coverage(font_path: Path | str, text: str) -> list[str]:
    """Verify via fonttools that every printable character has a glyph (0 Tofu)."""
    fp = Path(font_path)
    font = TTFont(str(fp), fontNumber=0)
    cmap = font.getBestCmap() or {}
    missing: list[str] = []
    for ch in text:
        if ch.isspace() or ch in ("\n", "\r", "\t"):
            continue
        if ord(ch) not in cmap and ch not in missing:
            missing.append(ch)
    font.close()
    return missing


def apply_censor_regions(img: Image.Image, censor_regions: Iterable[dict] | None) -> Image.Image:
    """Apply feathered Gaussian blur to normalized censor regions while preserving aspect ratio."""
    regions = list(censor_regions or [])
    if not regions:
        return img
    base = img.convert("RGB")
    w, h = base.size
    for reg in regions:
        x0 = max(0.0, min(1.0, float(reg.get("x0", 0.0))))
        y0 = max(0.0, min(1.0, float(reg.get("y0", 0.0))))
        x1 = max(x0, min(1.0, float(reg.get("x1", 0.0))))
        y1 = max(y0, min(1.0, float(reg.get("y1", 0.0))))
        px0, py0, px1, py1 = int(round(x0 * w)), int(round(y0 * h)), int(round(x1 * w)), int(round(y1 * h))
        if px1 - px0 < 4 or py1 - py0 < 4:
            continue
        radius = float(reg.get("blur_radius", 24.0))
        crop = base.crop((px0, py0, px1, py1)).filter(ImageFilter.GaussianBlur(radius=radius))
        mask = Image.new("L", (px1 - px0, py1 - py0), 255)
        pad = max(2, min((px1 - px0) // 6, (py1 - py0) // 6))
        inner = Image.new("L", (px1 - px0, py1 - py0), 0)
        from PIL import ImageDraw
        ImageDraw.Draw(inner).rounded_rectangle((pad, pad, px1 - px0 - pad, py1 - py0 - pad), radius=pad, fill=255)
        mask = inner.filter(ImageFilter.GaussianBlur(radius=max(4, pad // 2)))
        base.paste(crop, (px0, py0), mask)
    return base


_GAMMA_LUT_CACHE: dict[float, list[int]] = {}
_SPOTLIGHT_MASK_CACHE: dict[tuple, Image.Image] = {}
_HALOGEN_CACHE: dict[tuple[int, int], Image.Image] = {}


def _gamma_lut(gamma: float) -> list[int]:
    g = round(max(0.35, min(2.0, float(gamma))), 4)
    if g not in _GAMMA_LUT_CACHE:
        table = [int(round(255.0 * ((i / 255.0) ** g))) for i in range(256)]
        _GAMMA_LUT_CACHE[g] = table * 3
    return _GAMMA_LUT_CACHE[g]


def apply_gallery_grade(
    img: Image.Image,
    gamma_lift: str | float | None = "auto",
    contrast: float = 1.06,
    source_mean_luma: float | None = None,
) -> Image.Image:
    """Fast LUT-based gallery shadow recovery for dark-toned paintings (luma < 55 -> gamma 0.84)."""
    if gamma_lift is None:
        return img
    if isinstance(gamma_lift, str):
        if gamma_lift.strip().lower() != "auto":
            return img
        if source_mean_luma is None:
            from PIL import ImageStat
            thumb = img.resize((128, 128), Image.Resampling.BILINEAR).convert("L")
            source_mean_luma = float(ImageStat.Stat(thumb).mean[0])
        if source_mean_luma >= 55.0:
            return img
        gamma = 0.84
    else:
        gamma = float(gamma_lift)
        if abs(gamma - 1.0) <= 1e-3:
            return img

    graded = img.convert("RGB").point(_gamma_lut(gamma))
    if abs(contrast - 1.0) > 1e-3:
        graded = ImageEnhance.Contrast(graded).enhance(contrast)
    return graded


def apply_multi_spotlight(
    img: Image.Image,
    spots: list[tuple[float, float, float]],
    intensity: float = 1.0,
    *,
    dim_alpha: float = 0.48,
    spot_gamma: float = 0.72,
    inner_brightness: float = 1.15,
    inner_contrast: float = 1.12,
    halogen_tint: float = 0.07,
    feather_ratio: float = 0.35,
) -> Image.Image:
    """Borderless multi-point museum halogen spotlight combining radial masks via ImageChops.lighter."""
    t = max(0.0, min(1.0, float(intensity)))
    if t <= 1e-4 or not spots:
        return img
    w, h = img.size
    from PIL import ImageDraw
    spots_key = tuple((round(cx, 5), round(cy, 5), round(rr, 5)) for cx, cy, rr in spots)
    m_key = (w, h, spots_key, round(float(feather_ratio), 4))
    combined_mask = _SPOTLIGHT_MASK_CACHE.get(m_key)
    if combined_mask is None:
        # Compute soft radial mask at 0.5x resolution for 4x faster GaussianBlur, then bilinear upscale
        mw, mh = max(64, w // 2), max(64, h // 2)
        combined_half = Image.new("L", (mw, mh), 0)
        for cx, cy, radius_ratio in spots:
            px_cx = cx * mw
            px_cy = cy * mh
            r_outer = max(6.0, float(radius_ratio) * min(mw, mh))
            r_inner = r_outer * max(0.15, 1.0 - float(feather_ratio))
            m = Image.new("L", (mw, mh), 0)
            ImageDraw.Draw(m).ellipse((px_cx - r_inner, px_cy - r_inner, px_cx + r_inner, px_cy + r_inner), fill=255)
            blur_r = max(2.0, (r_outer - r_inner))
            m = m.filter(ImageFilter.GaussianBlur(radius=blur_r))
            combined_half = ImageChops.lighter(combined_half, m)
        combined_mask = combined_half.resize((w, h), Image.Resampling.BILINEAR)
        if len(_SPOTLIGHT_MASK_CACHE) > 64:
            _SPOTLIGHT_MASK_CACHE.clear()
        _SPOTLIGHT_MASK_CACHE[m_key] = combined_mask

    eff_dim = 1.0 - float(dim_alpha) * t
    darkened = ImageEnhance.Brightness(img).enhance(max(0.05, eff_dim))

    eff_gamma = 1.0 + (float(spot_gamma) - 1.0) * t
    lit = img.convert("RGB").point(_gamma_lut(eff_gamma))
    lit = ImageEnhance.Brightness(lit).enhance(1.0 + (float(inner_brightness) - 1.0) * t)
    lit = ImageEnhance.Contrast(lit).enhance(1.0 + (float(inner_contrast) - 1.0) * t)
    if halogen_tint > 1e-4:
        halogen = _HALOGEN_CACHE.get((w, h))
        if halogen is None:
            halogen = Image.new("RGB", (w, h), (255, 245, 224))
            _HALOGEN_CACHE[(w, h)] = halogen
        lit = Image.blend(lit, halogen, max(0.0, min(0.15, float(halogen_tint) * t)))

    return Image.composite(lit, darkened, combined_mask)


def apply_soft_spotlight(
    img: Image.Image,
    cx: float,
    cy: float,
    radius_ratio: float,
    intensity: float = 1.0,
    *,
    dim_alpha: float = 0.48,
    spot_gamma: float = 0.72,
    inner_brightness: float = 1.15,
    inner_contrast: float = 1.12,
    halogen_tint: float = 0.07,
    feather_ratio: float = 0.35,
) -> Image.Image:
    """Borderless (0px stroke) museum halogen pin-spotlight with gamma lift + warm #FFF5E0 glow."""
    return apply_multi_spotlight(
        img,
        [(cx, cy, radius_ratio)],
        intensity=intensity,
        dim_alpha=dim_alpha,
        spot_gamma=spot_gamma,
        inner_brightness=inner_brightness,
        inner_contrast=inner_contrast,
        halogen_tint=halogen_tint,
        feather_ratio=feather_ratio,
    )
