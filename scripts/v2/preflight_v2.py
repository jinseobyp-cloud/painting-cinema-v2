# -*- coding: utf-8 -*-
"""Stage 3: 5-Point Automatic Pre-flight Quality Check Gate (painting-cinema-v2).

Blocks rendering immediately if ANY of the 5 checks returns FAIL:
  ① Subtitle line count 100% match (0 missing lines)
  ② 0 time overlaps between consecutive subtitles
  ③ Chapter audio duration vs. last subtitle end-time alignment
  ④ Speaking-rate outlier check (chars / sec: flag > 10.0 or < 1.5)
  ⑤ Cut-boundary silence check (first 0.05s & last 0.05s of every chapter WAV <= -40.0 dB)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .chapter_cut_v2 import EDGE_WINDOW_SEC, SILENCE_THRESHOLD_DB, measure_edge_silence_db

MAX_CPS = 10.0
MIN_CPS = 1.5


def _count_readable_chars(text: str) -> int:
    cleaned = re.sub(r"[『』「」《》〈〉<>[\]\"'“”‘’（）()、。・！？!?—―–…·•\s\u3000]+", "", text)
    return len(cleaned)


def run_preflight_5checks(
    source_units: list[dict],
    aligned_subs: list[dict],
    chapters_with_audio: list[dict],
    report_path: Path | None = None,
    silence_threshold_db: float = SILENCE_THRESHOLD_DB,
    edge_window_sec: float = EDGE_WINDOW_SEC,
    max_cps: float = MAX_CPS,
    min_cps: float = MIN_CPS,
) -> dict:
    # ① 100% line count match (0 missing)
    aligned_by_id = {str(s.get("unit_id")): s for s in aligned_subs if s.get("unit_id")}
    missing: list[dict] = []
    for u in source_units:
        uid = str(u.get("unit_id"))
        if uid not in aligned_by_id or not str(aligned_by_id[uid].get("display_text") or aligned_by_id[uid].get("text", "")).strip():
            missing.append({"unit_id": uid, "text": u.get("text", "")})
    c1_pass = (len(missing) == 0) and (len(aligned_subs) == len(source_units))

    # ② Zero overlaps
    ordered = sorted(aligned_subs, key=lambda s: (float(s["start"]), float(s["end"])))
    overlaps: list[dict] = []
    for i in range(len(ordered) - 1):
        a, b = ordered[i], ordered[i + 1]
        gap = float(b["start"]) - float(a["end"])
        if gap < -1e-4:
            overlaps.append({
                "prev_id": a.get("unit_id"),
                "prev_end": round(float(a["end"]), 3),
                "next_id": b.get("unit_id"),
                "next_start": round(float(b["start"]), 3),
                "overlap_sec": round(-gap, 3),
            })
    c2_pass = len(overlaps) == 0

    # ③ Chapter audio duration vs. subtitle end time match
    ch_end_issues: list[dict] = []
    ch_end_summary: list[dict] = []
    for idx, ch in enumerate(chapters_with_audio):
        cid = ch["chapter_id"]
        ch_dur = float(ch["duration_sec"])
        is_last = (idx == len(chapters_with_audio) - 1)
        max_tail_gap = 12.0 if is_last else 6.0
        ch_subs = [s for s in aligned_subs if s.get("chapter_id") == cid]
        if not ch_subs:
            ch_end_issues.append({"chapter_id": cid, "issue": "no_subtitles"})
            continue
        last_local_end = max(float(s.get("local_end", float(s["end"]) - float(ch["start_sec"]))) for s in ch_subs)
        diff = ch_dur - last_local_end
        ch_end_summary.append({
            "chapter_id": cid,
            "audio_dur_sec": round(ch_dur, 2),
            "last_sub_end_sec": round(last_local_end, 2),
            "tail_gap_sec": round(diff, 2),
            "max_allowed_tail_sec": max_tail_gap,
        })
        # Fail if subtitle exceeds WAV duration (>0.05s) or ends too early
        # (final chapter allows up to 12.0s for closing linger & silent ending card)
        if diff < -0.05 or diff > max_tail_gap:
            ch_end_issues.append({
                "chapter_id": cid,
                "audio_dur_sec": round(ch_dur, 2),
                "last_sub_end_sec": round(last_local_end, 2),
                "tail_gap_sec": round(diff, 2),
                "max_allowed_tail_sec": max_tail_gap,
            })
    c3_pass = len(ch_end_issues) == 0

    # ④ Speaking rate outliers (chars / sec)
    speed_outliers: list[dict] = []
    cps_values: list[float] = []
    for s in ordered:
        dur = max(0.01, float(s["end"]) - float(s["start"]))
        disp = str(s.get("display_text") or s.get("text", ""))
        n_ch = _count_readable_chars(disp)
        cps = n_ch / dur
        cps_values.append(cps)
        if cps > max_cps or cps < min_cps:
            speed_outliers.append({
                "unit_id": s.get("unit_id"),
                "chapter_id": s.get("chapter_id"),
                "chars": n_ch,
                "duration_sec": round(dur, 2),
                "cps": round(cps, 2),
                "reason": "too_fast" if cps > max_cps else "too_slow",
                "text": disp,
            })
    min_cps_seen = min(cps_values) if cps_values else 0.0
    max_cps_seen = max(cps_values) if cps_values else 0.0
    avg_cps = (sum(cps_values) / len(cps_values)) if cps_values else 0.0
    c4_pass = len(speed_outliers) == 0

    # ⑤ Cut-boundary silence check (first 0.05s & last 0.05s <= -40 dB)
    edge_results: list[dict] = []
    edge_fails: list[dict] = []
    for ch in chapters_with_audio:
        wav_path = Path(ch["audio_path"])
        stats = measure_edge_silence_db(wav_path, window_sec=edge_window_sec)
        ok = (stats["head_005s_db"] <= silence_threshold_db) and (stats["tail_005s_db"] <= silence_threshold_db)
        row = {"chapter_id": ch["chapter_id"], **stats, "status": "PASS" if ok else "FAIL"}
        edge_results.append(row)
        if not ok:
            edge_fails.append(row)
    c5_pass = len(edge_fails) == 0

    all_pass = c1_pass and c2_pass and c3_pass and c4_pass and c5_pass
    report = {
        "overall": "PASS" if all_pass else "FAIL",
        "source_count": len(source_units),
        "aligned_count": len(aligned_subs),
        "checks": [
            {
                "id": 1,
                "name": "① 자막 줄 수 100% 일치 (누락 0건)",
                "status": "PASS" if c1_pass else "FAIL",
                "detail": f"{len(aligned_subs)}/{len(source_units)}줄 일치, 누락 {len(missing)}건",
                "missing": missing,
            },
            {
                "id": 2,
                "name": "② 자막 간 시간 겹침 0건",
                "status": "PASS" if c2_pass else "FAIL",
                "detail": f"겹침 {len(overlaps)}건",
                "overlaps": overlaps,
            },
            {
                "id": 3,
                "name": "③ 챕터 오디오 길이–자막 종료 일치",
                "status": "PASS" if c3_pass else "FAIL",
                "detail": f"이탈 {len(ch_end_issues)}건 (총 {len(chapters_with_audio)}개 챕터)",
                "chapters": ch_end_summary,
                "issues": ch_end_issues,
            },
            {
                "id": 4,
                "name": f"④ 말속도 이상치 검사 ({min_cps:.1f}~{max_cps:.1f}자/초)",
                "status": "PASS" if c4_pass else "FAIL",
                "detail": f"이상치 {len(speed_outliers)}건 (평균 {avg_cps:.2f}자/초, 범위 {min_cps_seen:.2f}~{max_cps_seen:.2f})",
                "outliers": speed_outliers,
            },
            {
                "id": 5,
                "name": f"⑤ 절단면 0.05초 무음 확인 (≤ {silence_threshold_db:.0f} dB)",
                "status": "PASS" if c5_pass else "FAIL",
                "detail": f"위반 {len(edge_fails)}/{len(chapters_with_audio)}개 챕터",
                "edges": edge_results,
                "fails": edge_fails,
            },
        ],
    }

    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def format_preflight_5table(report: dict) -> str:
    lines = [
        "| # | 검사 항목 | 결과 | 상세 |",
        "|---|---|---|---|",
    ]
    for c in report["checks"]:
        lines.append(f"| {c['id']} | {c['name']} | **{c['status']}** | {c['detail']} |")
    lines.append(f"\n전체 판정: **{report['overall']}**")
    return "\n".join(lines)
