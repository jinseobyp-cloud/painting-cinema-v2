"""3-Bus One-Pass FFmpeg Audio Mixer (Voice + Multi-BGM Cue Sheet + Subtle Foley SFX)."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from core_utils import _safe_replace

# Narration clarity & dynamics stabilization (initial consonant & ending protection)
CLIP_HEAD_PAD_SEC = 0.05       # Min leading silence margin before initial consonant
CLIP_TAIL_PAD_SEC = 0.15       # Min trailing silence margin after final syllable
CLIP_START_FADE_IN_SEC = 0.01  # Max 10ms fade-in so initial attack is preserved
NARRATION_CLARITY_FILTER = (
    "acompressor=threshold=-20dB:ratio=2.5:attack=5:release=120:makeup=2dB,"
    "equalizer=f=3000:t=q:w=1.2:g=2"
)


def mix_three_bus_audio(
    project: dict[str, Any],
    timeline: dict[str, Any],
    root: Path,
    out_m4a: Path | str,
    *,
    bgm_stem_out: Path | str | None = None,
    clean_stem_out: Path | str | None = None,
) -> Path:
    """Mix Bus 1 (Voice), Bus 2 (Pre-normalized Multi-BGM with acrossfade & gentle sidechain), Bus 3 (Foley) -> AAC 192k 48kHz."""
    total_dur = float(timeline["total_duration_sec"])
    out_p = Path(out_m4a)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_suffix(".tmp.m4a")

    voice_tracks: list[dict[str, Any]] = []
    for sc in timeline.get("scenes", []):
        for vt in sc.get("voice_tracks", []):
            if Path(vt["path"]).exists():
                voice_tracks.append(vt)

    audio_cfg = project.get("audio") or {}
    bgm_tracks = [b for b in (audio_cfg.get("bgm_tracks") or []) if b.get("path")]
    sfx_events = [s for s in (audio_cfg.get("sfx_events") or []) if s.get("path")]
    is_human = str(audio_cfg.get("voice_mode") or "human") == "human"
    bgm_gain_db = float(audio_cfg.get("bgm_base_gain_db", 0.0))

    inputs: list[str] = []
    filters: list[str] = []
    idx = 0

    # Base silent bed of exact total_dur
    inputs.extend(["-f", "lavfi", "-t", f"{total_dur:.4f}", "-i", "anullsrc=r=48000:cl=stereo"])
    silence_idx = idx
    idx += 1

    # Bus 1: Voice (with initial consonant / ending clarity stabilization)
    bus1_labels: list[str] = []
    for vidx, vt in enumerate(voice_tracks):
        inputs.extend(["-i", str(vt["path"])])
        delay_ms = max(0, int(round(float(vt["timeline_offset_sec"]) * 1000.0)))
        fade_in_sec = min(CLIP_START_FADE_IN_SEC, max(0.0, float(vt.get("fade_in_sec", CLIP_START_FADE_IN_SEC))))
        lbl = f"v{vidx}"
        chain = (
            f"[{idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"highpass=f=80,{NARRATION_CLARITY_FILTER}"
        )
        if fade_in_sec > 0.0:
            chain += f",afade=t=in:st=0:d={fade_in_sec:.3f}"
        chain += f",adelay={delay_ms}|{delay_ms}[{lbl}]"
        filters.append(chain)
        bus1_labels.append(f"[{lbl}]")
        idx += 1

    if bus1_labels:
        filters.append(
            f"[{silence_idx}:a]{''.join(bus1_labels)}amix=inputs={len(bus1_labels)+1}:duration=first:dropout_transition=0:normalize=0,"
            f"loudnorm=I=-16:TP=-1.5:LRA=11[bus1]"
        )
    else:
        filters.append(f"[{silence_idx}:a]anull[bus1]")

    # Bus 2: Per-track pre-normalized Multi-BGM cue sheet (-23 LUFS base -> -29~-30 LUFS ducked)
    if bgm_tracks:
        bgm_labels: list[str] = []
        for bidx, bgm in enumerate(bgm_tracks):
            bp = Path(bgm["path"])
            if not bp.is_absolute():
                bp = root / bp
            inputs.extend(["-stream_loop", "-1", "-i", str(bp)])
            seg_dur = float(bgm.get("duration_sec") or (total_dur / len(bgm_tracks) + (3.0 if bidx < len(bgm_tracks) - 1 else 0.0)))
            lbl = f"b{bidx}"
            target_lufs = float(bgm.get("target_lufs", -23.0))
            dyn_filter = str(bgm.get("dynamics_filter") or "acompressor=threshold=-26dB:ratio=2.5:attack=30:release=250:makeup=2").strip()
            eq_filter = str(bgm.get("eq_filter") or "").strip()
            chain = (
                f"[{idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"atrim=0:{seg_dur:.4f},asetpts=PTS-STARTPTS,"
                f"{dyn_filter},"
            )
            if eq_filter:
                chain += f"{eq_filter},"
            chain += f"loudnorm=I={target_lufs:.1f}:TP=-2.0:LRA=9[{lbl}]"
            filters.append(chain)
            bgm_labels.append(f"[{lbl}]")
            idx += 1

        if len(bgm_labels) == 1:
            filters.append(f"{bgm_labels[0]}atrim=0:{total_dur:.4f},volume={bgm_gain_db:+.2f}dB[bgm_raw]")
        else:
            cur = bgm_labels[0]
            for j in range(1, len(bgm_labels)):
                nxt_lbl = f"bxf{j}" if j < len(bgm_labels) - 1 else "bgm_xf"
                filters.append(f"{cur}{bgm_labels[j]}acrossfade=d=3.0:c1=tri:c2=tri[{nxt_lbl}]")
                cur = f"[{nxt_lbl}]"
            filters.append(f"{cur}atrim=0:{total_dur:.4f},volume={bgm_gain_db:+.2f}dB[bgm_raw]")

        fade_start = max(0.0, total_dur - 2.8)
        filters.append(f"[bgm_raw]afade=t=in:st=0:d=0.6,afade=t=out:st={fade_start:.4f}:d=2.8:curve=exp[bgm_faded]")
        if bus1_labels:
            filters.append("[bus1]asplit=2[bus1_mix][bus1_sc_raw]")
            # Mute sidechain trigger during tracks marked no_duck=True (e.g. Track 1 solo piano)
            sc_mute_exprs: list[str] = []
            cur_t = 0.0
            for bidx, bgm in enumerate(bgm_tracks):
                seg_dur = float(bgm.get("duration_sec") or (total_dur / len(bgm_tracks) + (3.0 if bidx < len(bgm_tracks) - 1 else 0.0)))
                xf = 3.0 if bidx < len(bgm_tracks) - 1 else 0.0
                end_t = cur_t + max(0.0, seg_dur - xf)
                if bgm.get("no_duck"):
                    sc_mute_exprs.append(f"between(t,{cur_t:.4f},{end_t:.4f})")
                cur_t = end_t
            if sc_mute_exprs:
                expr = "+".join(sc_mute_exprs)
                filters.append(f"[bus1_sc_raw]volume=0:enable='{expr}'[bus1_sc]")
            else:
                filters.append("[bus1_sc_raw]anull[bus1_sc]")
            # Anti-pumping shallow ducking (2.5-3.0 dB max depth, 1.2s release)
            filters.append("[bgm_faded][bus1_sc]sidechaincompress=threshold=0.012:ratio=1.5:attack=300:release=1200:knee=6[bus2]")
            bus1_ref = "[bus1_mix]"
        else:
            filters.append("[bgm_faded]anull[bus2]")
            bus1_ref = "[bus1]"
    else:
        filters.append(f"[{silence_idx}:a]anull[bus2]")
        bus1_ref = "[bus1]"

    # Bus 3: Subtle Foley SFX (with optional trim, fade, bandpass, vol <= 0.35)
    sfx_labels: list[str] = []
    for sidx, sfx in enumerate(sfx_events):
        sp = Path(sfx["path"])
        if not sp.is_absolute():
            sp = root / sp
        if not sp.exists():
            continue
        inputs.extend(["-i", str(sp)])
        delay_ms = max(0, int(round(float(sfx.get("offset_sec", 0.0)) * 1000.0)))
        vol = min(0.35, max(0.01, float(sfx.get("volume", 0.22))))
        lp_hz = int(sfx.get("lowpass_hz", 4500))
        hp_hz = int(sfx.get("highpass_hz", 0))
        max_dur = sfx.get("max_duration_sec")
        fi = float(sfx.get("fade_in_sec", 0.0))
        fo = float(sfx.get("fade_out_sec", 0.0))

        lbl = f"s{sidx}"
        chain = f"[{idx}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        if max_dur is not None:
            md = max(0.2, float(max_dur))
            chain += f",atrim=0:{md:.4f},asetpts=PTS-STARTPTS"
            if fi > 0.0:
                chain += f",afade=t=in:st=0:d={fi:.4f}"
            if fo > 0.0:
                chain += f",afade=t=out:st={max(0.0, md - fo):.4f}:d={fo:.4f}"
        if hp_hz > 0:
            chain += f",highpass=f={hp_hz}"
        chain += f",lowpass=f={lp_hz},volume={vol:.3f},adelay={delay_ms}|{delay_ms}[{lbl}]"
        filters.append(chain)
        sfx_labels.append(f"[{lbl}]")
        idx += 1

    if sfx_labels:
        filters.append(f"[{silence_idx}:a]{''.join(sfx_labels)}amix=inputs={len(sfx_labels)+1}:duration=first:dropout_transition=0:normalize=0[bus3]")
        bus3_ref = "[bus3]"
    else:
        bus3_ref = None

    # Split bus2 / bus3 if stem outputs are requested
    bus2_main = "[bus2]"
    if bgm_stem_out or clean_stem_out:
        n_b2 = 1 + (1 if bgm_stem_out else 0) + (1 if clean_stem_out else 0)
        b2_tags = [f"[bus2_m{k}]" for k in range(n_b2)]
        filters.append(f"[bus2]asplit={n_b2}{''.join(b2_tags)}")
        bus2_main = b2_tags[0]
        b2_next = 1
        bgm_stem_lbl = b2_tags[b2_next] if bgm_stem_out else None
        if bgm_stem_out:
            b2_next += 1
        clean_b2_lbl = b2_tags[b2_next] if clean_stem_out else None
    else:
        bgm_stem_lbl = None
        clean_b2_lbl = None

    if bus3_ref and clean_stem_out:
        filters.append(f"{bus3_ref}asplit=2[bus3_main][bus3_clean]")
        bus3_main = "[bus3_main]"
        bus3_clean = "[bus3_clean]"
    else:
        bus3_main = bus3_ref
        bus3_clean = None

    if bus3_ref:
        filters.append(f"{bus1_ref}{bus2_main}{bus3_main}amix=inputs=3:duration=first:dropout_transition=0:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    else:
        filters.append(f"{bus1_ref}{bus2_main}amix=inputs=2:duration=first:dropout_transition=0:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]")

    if clean_stem_out:
        if bus3_clean:
            filters.append(f"{clean_b2_lbl}{bus3_clean}amix=inputs=2:duration=first:dropout_transition=0:normalize=0[clean_out]")
        else:
            filters.append(f"{clean_b2_lbl}anull[clean_out]")

    cmd = ["ffmpeg", "-y", "-nostdin", *inputs, "-filter_complex", ";".join(filters)]
    cmd.extend(["-map", "[aout]", "-t", f"{total_dur:.4f}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(tmp_p)])

    tmp_bgm = Path(bgm_stem_out).with_suffix(".tmp.m4a") if bgm_stem_out else None
    if tmp_bgm and bgm_stem_lbl:
        tmp_bgm.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["-map", bgm_stem_lbl, "-t", f"{total_dur:.4f}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(tmp_bgm)])

    tmp_clean = Path(clean_stem_out).with_suffix(".tmp.m4a") if clean_stem_out else None
    if tmp_clean:
        tmp_clean.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["-map", "[clean_out]", "-t", f"{total_dur:.4f}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(tmp_clean)])

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=240)
    if tmp_bgm and bgm_stem_out:
        _safe_replace(tmp_bgm, Path(bgm_stem_out))
    if tmp_clean and clean_stem_out:
        _safe_replace(tmp_clean, Path(clean_stem_out))
    return _safe_replace(tmp_p, out_p)


def mux_video_and_audio(video_mp4: Path | str, audio_m4a: Path | str, out_mp4: Path | str) -> Path:
    """Mux video stream and AAC audio stream without re-encoding (-c:v copy -c:a copy)."""
    out_p = Path(out_mp4)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_suffix(".tmp.mp4")
    cmd = [
        "ffmpeg", "-y", "-nostdin",
        "-i", str(video_mp4), "-i", str(audio_m4a),
        "-c:v", "copy", "-c:a", "copy",
        "-map", "0:v:0", "-map", "1:a:0",
        "-shortest",
        str(tmp_p),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    return _safe_replace(tmp_p, out_p)
