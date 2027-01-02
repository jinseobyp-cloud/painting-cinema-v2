# -*- coding: utf-8 -*-
"""Stage 1: Dual-Script Mapping (이중 대본 매핑) for painting-cinema-v2.

Maintains a strict 1:1 pair for every subtitle line (Korean & Japanese supported):
  (A) tts_text     : Pronunciation script for TTS & stable-ts forced alignment ONLY.
                     - 100% strips brackets/quotes (『』, 「」, 《》, 〈〉, etc.)
                     - Converts proper nouns & numbers into spoken readings (hiragana/hangul)
                     - Inserts exactly 2 blank lines (`\\n\\n\\n`) between chapters
  (B) display_text : On-screen subtitle script.
                     - Preserves original kanji, Arabic numerals (1849年 etc.), and 『』.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TTS_STRIP_CHARS = "『』「」《》〈〉<>[]\"'“”‘’"
DASH_ELLIPSIS_CHARS = "—―–…·•"

_JA_DICT_CANDIDATES = [
    Path(r"C:\Users\jinse\OneDrive\바탕 화면\Motionlesstales_JP\jp_pronunciation_dict.json"),
    Path(__file__).resolve().parents[2] / "assets" / "jp_pronunciation_dict.json",
]

_JA_FALLBACK_READINGS: dict[str, str] = {
    "木曽路ノ奥 阿弥陀ヶ滝": "きそじのおく、あみだがたき",
    "木曽路ノ奥 阿弥陀ヶ瀧": "きそじのおく、あみだがたき",
    "阿弥陀ヶ滝": "あみだがたき",
    "阿弥陀ヶ瀧": "あみだがたき",
    "花鳥画 芥子": "かちょうが、けし",
    "芥子": "けし",
    "炎も貧しさも折る": "ほのおもまずしさもおる",
    "数千枚の下絵": "すうせんまいのしたえ",
    "下絵": "したえ",
    "山下白雨": "さんかはくう",
    "三大役物": "さんだいやくもの",
    "明暗法": "めいあんほう",
    "突風": "とっぷう",
    "静物画": "せいぶつが",
    "大火": "たいか",
    "画狂老人卍": "がきょうろうじんまんじ",
    "鉤爪": "かぎづめ",
    "懐紙": "かいし",
    "貧しさ": "まずしさ",
    "最晩年": "さいばんねん",
    "富士越龍図": "ふじこしりゅうず",
    "黒煙": "こくえん",
    "星月夜": "ほしづきよ",
    "静寂": "せいじゃく",
    "三隻の小舟": "さんせきのこぶね",
    "小舟": "こぶね",
    "ドビュッシー": "ドビュッシー",
    "楽譜": "がくふ",
    "娘のお栄": "むすめのおえい",
    "お栄": "おえい",
    "自然の理": "しぜんのことわり",
    "富嶽百景": "ふがくひゃっけい",
    "切り花": "きりばな",
}

_KO_DIGITS = ["", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구"]
_JA_DIGITS = ["", "いち", "に", "さん", "よん", "ご", "ろく", "なな", "はち", "きゅう"]


def int_to_ja_hiragana(n: int) -> str:
    """Convert non-negative integer (0..99999999) into natural Japanese hiragana reading."""
    if n == 0:
        return "ぜろ"
    if n < 0:
        return "まいなす" + int_to_ja_hiragana(-n)

    def _under_10000(x: int) -> str:
        parts: list[str] = []
        th = x // 1000
        x %= 1000
        if th:
            if th == 1:
                parts.append("せん")
            elif th == 3:
                parts.append("さんぜん")
            elif th == 8:
                parts.append("はっせん")
            else:
                parts.append(_JA_DIGITS[th] + "せん")
        hu = x // 100
        x %= 100
        if hu:
            if hu == 1:
                parts.append("ひゃく")
            elif hu == 3:
                parts.append("さんびゃく")
            elif hu == 6:
                parts.append("ろっぴゃく")
            elif hu == 8:
                parts.append("はっぴゃく")
            else:
                parts.append(_JA_DIGITS[hu] + "ひゃく")
        te = x // 10
        x %= 10
        if te:
            if te == 1:
                parts.append("じゅう")
            else:
                parts.append(_JA_DIGITS[te] + "じゅう")
        if x:
            parts.append(_JA_DIGITS[x])
        return "".join(parts)

    out: list[str] = []
    man = n // 10000
    rem = n % 10000
    if man:
        out.append(_under_10000(man) + "まん")
    if rem:
        out.append(_under_10000(rem))
    return "".join(out)


def int_to_ko_hangul(n: int) -> str:
    """Convert non-negative integer into Sino-Korean hangul reading."""
    if n == 0:
        return "영"
    if n < 0:
        return "마이너스 " + int_to_ko_hangul(-n)

    def _under_10000(x: int) -> str:
        parts: list[str] = []
        for val, unit in ((1000, "천"), (100, "백"), (10, "십")):
            d = x // val
            x %= val
            if d:
                parts.append((_KO_DIGITS[d] if d > 1 else "") + unit)
        if x:
            parts.append(_KO_DIGITS[x])
        return "".join(parts)

    out: list[str] = []
    man = n // 10000
    rem = n % 10000
    if man:
        out.append((_under_10000(man) if man > 1 else "") + "만")
    if rem:
        out.append(_under_10000(rem))
    return "".join(out)


def _convert_numbers_ja(text: str) -> str:
    # Special Japanese counters for natural TTS/alignment readings
    def _rep_year(m: re.Match[str]) -> str:
        y = int(m.group(1))
        base = int_to_ja_hiragana(y)
        if base.endswith("よん"):
            base = base[:-2] + "よ"
        elif base.endswith("なな"):
            pass
        return base + "ねん"

    def _rep_sai(m: re.Match[str]) -> str:
        age = int(m.group(1))
        base = int_to_ja_hiragana(age)
        if base.endswith("じゅう"):
            base = base[:-2] + "ゅっ"
        elif base.endswith("いち"):
            base = base[:-2] + "いっ"
        elif base.endswith("はち"):
            base = base[:-2] + "はっ"
        return base + "さい"

    def _rep_generic(m: re.Match[str]) -> str:
        return int_to_ja_hiragana(int(m.group(0)))

    text = re.sub(r"(\d+)年", _rep_year, text)
    text = re.sub(r"(\d+)歳", _rep_sai, text)
    text = re.sub(r"\d+", _rep_generic, text)
    return text


def _convert_numbers_ko(text: str) -> str:
    return re.sub(r"\d+", lambda m: int_to_ko_hangul(int(m.group(0))), text)


def load_pronunciation_dict(language: str = "ja", extra_dict_path: Path | None = None) -> list[tuple[str, str]]:
    rules: dict[str, str] = {}
    if language == "ja":
        rules.update(_JA_FALLBACK_READINGS)
        candidates = ([extra_dict_path] if extra_dict_path else []) + _JA_DICT_CANDIDATES
        for cand in candidates:
            if cand and cand.is_file():
                data = json.loads(cand.read_text(encoding="utf-8"))
                loaded = data.get("rules", data) if isinstance(data, dict) else {}
                if isinstance(loaded, dict):
                    rules.update({str(k): str(v) for k, v in loaded.items() if not str(k).startswith("_")})
                break
    elif extra_dict_path and extra_dict_path.is_file():
        data = json.loads(extra_dict_path.read_text(encoding="utf-8"))
        loaded = data.get("rules", data) if isinstance(data, dict) else {}
        if isinstance(loaded, dict):
            rules.update({str(k): str(v) for k, v in loaded.items() if not str(k).startswith("_")})
    return sorted(rules.items(), key=lambda kv: len(kv[0]), reverse=True)


def normalize_display_text(raw_text: str) -> str:
    """(B) Screen subtitle text: keep kanji, Arabic numbers, and 『』 intact."""
    return raw_text.replace("《", "『").replace("》", "』").strip()


def build_tts_text(
    raw_text: str,
    language: str = "ja",
    readings: list[tuple[str, str]] | None = None,
) -> str:
    """(A) TTS pronunciation text: strip ALL brackets/symbols & replace proper nouns/numbers."""
    if readings is None:
        readings = load_pronunciation_dict(language=language)

    t = raw_text.replace("\r", " ").replace("\n", "")
    # Remove all brackets and quotes
    for ch in TTS_STRIP_CHARS:
        t = t.replace(ch, "")
    # Normalize dashes/ellipses
    for ch in DASH_ELLIPSIS_CHARS:
        t = t.replace(ch, "、")
    # Longest-key-first proper noun / reading replacements
    for src, dst in readings:
        t = t.replace(src, dst)
    # Remove parenthetical furigana readings if present
    t = re.sub(r"[（(][ぁ-んァ-ヶー\s]+[)）]", "", t)
    t = t.replace("（", "、").replace("）", "").replace("(", "、").replace(")", "")
    # Convert remaining Arabic numbers to spoken pronunciation
    if language == "ja":
        t = _convert_numbers_ja(t)
    elif language == "ko":
        t = _convert_numbers_ko(t)
    # Clean whitespace & duplicate commas
    t = re.sub(r"[ \t\u3000]+", " ", t)
    t = re.sub(r"、{2,}", "、", t)
    t = re.sub(r"、\s+、", "、", t)
    return t.strip()


def normalize_for_alignment(tts_text: str) -> str:
    """Strip punctuation/whitespace from (A) tts_text for clean stable-ts character matching."""
    t = tts_text.replace("\r", "").replace("\n", "")
    for ch in TTS_STRIP_CHARS + "（）()":
        t = t.replace(ch, "")
    t = re.sub(r"[、。・！？!?—―–…·•\s\u3000]+", "", t)
    return t.strip()


def build_dual_script_manifest(
    chapters: list[dict],
    out_dir: Path,
    language: str = "ja",
    extra_dict_path: Path | None = None,
) -> dict:
    """Create 1:1 dual-script manifest and single-call TTS script separated by \\n\\n\\n."""
    out_dir.mkdir(parents=True, exist_ok=True)
    readings = load_pronunciation_dict(language=language, extra_dict_path=extra_dict_path)

    manifest_chapters: list[dict] = []
    tts_chapter_blocks: list[str] = []

    for ch in chapters:
        dual_units: list[dict] = []
        tts_lines: list[str] = []
        for u in ch["units"]:
            raw = str(u.get("text", ""))
            disp = normalize_display_text(raw)
            tts = build_tts_text(raw, language=language, readings=readings)
            aln = normalize_for_alignment(tts)
            dual_units.append({
                **u,
                "display_text": disp,
                "tts_text": tts,
                "align_text": aln,
            })
            if tts:
                tts_lines.append(tts)

        manifest_chapters.append({**ch, "units": dual_units})
        if tts_lines:
            tts_chapter_blocks.append("\n".join(tts_lines))

    # Single-call TTS script with EXACTLY 2 blank lines (\n\n\n) between chapters
    tts_full_script = "\n\n\n".join(tts_chapter_blocks)
    tts_script_path = out_dir / "tts_single_call_script.txt"
    tts_script_path.write_text(tts_full_script, encoding="utf-8")

    manifest = {
        "schema_version": "painting-cinema-v2-dual-script",
        "language": language,
        "chapter_separator": "\\n\\n\\n",
        "tts_script_path": str(tts_script_path),
        "total_units": sum(len(c["units"]) for c in manifest_chapters),
        "chapters": manifest_chapters,
    }
    manifest_path = out_dir / "dual_script_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
