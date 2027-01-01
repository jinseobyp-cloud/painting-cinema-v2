"""Artwork Acquisition & 4-Layer Copyright Evidence Archiving (Met / AIC / Wikimedia Commons)."""
from __future__ import annotations

import datetime as dt
import json
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image

from core_utils import _safe_replace, sha256_file


def acquire_artwork(
    project_root: Path,
    *,
    url: str | None = None,
    local_file: Path | str | None = None,
    artwork_id: str = "art_01",
    title: str = "",
    artist: str = "",
    date_display: str = "",
    collection: str = "",
    rights_basis: str = "Public-Domain",
    policy_risk_level: int = 0,
) -> dict[str, Any]:
    """Acquire an artwork image via HTTPS or local file and record 4-layer rights evidence."""
    art_dir = project_root / "assets" / "artworks"
    ev_dir = project_root / "evidence"
    art_dir.mkdir(parents=True, exist_ok=True)
    ev_dir.mkdir(parents=True, exist_ok=True)

    dst = art_dir / f"{artwork_id}.png"
    tmp = art_dir / f".tmp_{artwork_id}.png"

    if local_file:
        src_p = Path(local_file)
        with Image.open(src_p) as im:
            im.convert("RGB").save(tmp, format="PNG")
    elif url:
        if not url.lower().startswith("https://"):
            raise ValueError("Only HTTPS URLs are permitted for acquisition.")
        raw_tmp = art_dir / f".dl_{artwork_id}"
        req = urllib.request.Request(url, headers={"User-Agent": "painting-cinema-v1/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw_tmp.write_bytes(resp.read())
        with Image.open(raw_tmp) as im:
            im.convert("RGB").save(tmp, format="PNG")
        raw_tmp.unlink(missing_ok=True)
    else:
        raise ValueError("Either url or local_file is required.")

    _safe_replace(tmp, dst)
    with Image.open(dst) as im:
        w, h = im.size
    sha = sha256_file(dst)
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    ev_payload = {
        "artwork_id": artwork_id,
        "title": title,
        "artist": artist,
        "date_display": date_display,
        "collection": collection,
        "source_url": url or str(local_file),
        "acquired_at": now_iso,
        "image_sha256": sha,
        "dimensions": [w, h],
        "four_layer_rights": {
            "1_original_work": rights_basis,
            "2_digital_reproduction": rights_basis,
            "3_transformative_commentary": "Original philosophical/literary art-history documentary",
            "4_audio_licenses": "Recorded in evidence/audio_licenses.json",
        },
        "policy_risk_level": int(policy_risk_level),
    }
    ev_path = ev_dir / f"{artwork_id}_rights.json"
    ev_path.write_text(json.dumps(ev_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "id": artwork_id,
        "title": title,
        "artist": artist,
        "date_display": date_display,
        "collection": collection,
        "image_path": f"assets/artworks/{artwork_id}.png",
        "sha256": sha,
        "width": w,
        "height": h,
        "rights_basis": rights_basis,
        "policy_risk_level": int(policy_risk_level),
        "evidence_path": f"evidence/{artwork_id}_rights.json",
    }
