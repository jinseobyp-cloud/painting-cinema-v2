"""End-to-End & Negative Gate Test Suite for painting-cinema-v1."""
from __future__ import annotations

import copy
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageStat

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from acquire import acquire_artwork
from camera_engine import render_scene_frame
from core_utils import find_system_serif_font
from qa_gates import run_post_render_qa, run_pre_render_gates


def _make_painting(path: Path, w: int, h: int, bg: tuple[int, int, int], accent: tuple[int, int, int]) -> Path:
    im = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(im)
    for k in range(8):
        x0 = int(w * (0.1 + 0.09 * k))
        y0 = int(h * (0.15 + 0.06 * (k % 3)))
        draw.ellipse((x0, y0, x0 + w // 6, y0 + h // 5), fill=accent, outline=(240, 220, 180), width=4)
    im.save(path, format="PNG")
    return path


def _make_wav(path: Path, dur_sec: float, freq: float = 220.0, amp: float = 4000.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sr = 48000
    n = int(round(dur_sec * sr))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            val = int(round(amp * math.sin(2.0 * math.pi * freq * (i / float(sr)))))
            buf.extend(struct.pack("<hh", val, val))
        wf.writeframes(bytes(buf))
    return path


def _run_cli(*args: str, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "pipeline.py"), *args],
        capture_output=True, text=True, check=False, timeout=timeout,
    )


def main() -> int:
    # 1. Doctor check
    print("[STEP 1] Running doctor...", flush=True)
    doc = _run_cli("doctor", timeout=30)
    assert doc.returncode == 0, doc.stderr
    doc_json = json.loads(doc.stdout)
    assert doc_json["ok"] is True
    print("[PASS] doctor:", doc_json["python"], "Pillow", doc_json["pillow"], "fonttools", doc_json["fonttools"], flush=True)

    with tempfile.TemporaryDirectory(prefix="pcv1_test_") as tmp:
        root = Path(tmp) / "test_project"
        r_init = _run_cli("init", "--project", str(root), "--format", "anthology")
        assert r_init.returncode == 0, r_init.stderr

        # Create synthetic 3200x2000 landscape + 1800x2800 portrait paintings
        land_src = Path(tmp) / "land.png"
        port_src = Path(tmp) / "port.png"
        _make_painting(land_src, 3200, 2000, (38, 48, 64), (195, 145, 78))
        _make_painting(port_src, 1800, 2800, (58, 34, 34), (210, 175, 110))

        art1 = acquire_artwork(root, local_file=land_src, artwork_id="art_01", title="겨울의 들판", artist="가상 화가 A", date_display="1650", collection="가상 미술관")
        art2 = acquire_artwork(root, local_file=port_src, artwork_id="art_02", title="붉은 초상", artist="가상 화가 B", date_display="1720", collection="가상 소장처")

        # Create synthetic WAVs (1 scene WAV + 2 unit WAVs) and 2 BGM sine tracks
        _make_wav(root / "assets" / "voice_s01.wav", 3.0, freq=260.0, amp=5500.0)
        _make_wav(root / "assets" / "voice_u01.wav", 2.2, freq=300.0, amp=5500.0)
        _make_wav(root / "assets" / "voice_u02.wav", 2.2, freq=330.0, amp=5500.0)
        _make_wav(root / "assets" / "bgm" / "bgm1.wav", 18.0, freq=140.0, amp=1800.0)
        _make_wav(root / "assets" / "bgm" / "bgm2.wav", 18.0, freq=175.0, amp=1800.0)

        pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
        pj["title"] = "어둠 속에서 빛을 만지는 사람들"
        pj["artworks"] = [art1, art2]
        pj["audio"] = {
            "voice_mode": "human",
            "bgm_genre_tags": ["chamber_strings", "lyrical_piano"],
            "bgm_tracks": [
                {"path": "assets/bgm/bgm1.wav", "duration_sec": 14.0},
                {"path": "assets/bgm/bgm2.wav", "duration_sec": 18.0},
            ],
            "sfx_events": [],
        }
        pj["thumbnail"] = {
            "mode": "landscape_art",
            "gradient_side": "left",
            "spotlight": {"x": 0.65, "y": 0.45, "r": 0.22},
            "copy_lines": ["모두가 눈을 감은 들판,", "단 한 사람만 빛을 본다"],
        }
        pj["scenes"] = [
            {
                "id": "sc_01", "artwork_id": "art_01", "shot_type": "cold_open_macro",
                "chapter_title": "1장. 겨울의 들판",
                "start_roi": {"vw": 0.50, "cx": 0.45, "cy": 0.45},
                "end_roi": {"vw": 0.46, "cx": 0.48, "cy": 0.46},
                "scene_audio": "assets/voice_s01.wav",
                "cues": ["차가운 바람이 붓끝을 스치며", "[gold]어둠의 윤곽[/gold]을 드러낸다"],
                "pause_after_sec": 0.2,
            },
            {
                "id": "sc_02", "artwork_id": "art_01", "shot_type": "slow_push_in",
                "start_roi": {"vw": 0.85, "cx": 0.5, "cy": 0.5},
                "end_roi": {"vw": 0.60, "cx": 0.55, "cy": 0.48},
                "units": [
                    {"id": "u1", "audio": "assets/voice_u01.wav", "text": "화폭 안쪽의 인물은 끝내 고개를 들지 않았다"},
                    {"id": "u2", "audio": "assets/voice_u02.wav", "text": "멀리 지평선 위로 [blue]푸른 새벽[/blue]이 번진다"},
                ],
                "pause_after_sec": 0.2,
            },
            {"id": "sc_03", "artwork_id": "art_01", "shot_type": "pan_traverse", "duration_sec": 2.5,
             "start_roi": {"vw": 0.60, "cx": 0.35, "cy": 0.5}, "end_roi": {"vw": 0.60, "cx": 0.65, "cy": 0.5},
             "subtitle": "시선은 좌에서 우로 천천히 건너간다"},
            {"id": "sc_04", "artwork_id": "art_02", "shot_type": "vertical_tilt", "duration_sec": 2.5,
             "start_roi": {"cy": 0.30}, "end_roi": {"cy": 0.70},
             "subtitle": "붉은 세로 화폭을 따라 시선이 내려온다"},
            {"id": "sc_05", "artwork_id": "art_01", "shot_type": "focus_reveal", "duration_sec": 2.5,
             "start_roi": {"vw": 0.80, "cx": 0.5, "cy": 0.5},
             "spotlight": {"x": 0.52, "y": 0.45, "r": 0.16, "delay_sec": 0.4, "fade_in_sec": 0.6},
             "subtitle": "한 줄기 핀 조명이 [red]숨은 흔적[/red]을 비춘다"},
            {"id": "sc_06", "left_artwork_id": "art_01", "right_artwork_id": "art_02",
             "shot_type": "diptych_cinema", "active_side": "right", "duration_sec": 2.2,
             "subtitle": "두 시대의 화폭이 나란히 호흡한다"},
            {"id": "sc_07", "artwork_id": "art_01", "shot_type": "full_canvas_breathe",
             "duration_sec": 4.2, "zoom_from": 1.00, "zoom_to": 1.03},  # gallery_linger: NO subtitle!
            {"id": "sc_08", "artwork_id": "art_01", "shot_type": "literary_intertitle",
             "duration_sec": 2.5, "bg_color": "#F7F5F0",
             "plaque_lines": ["겨울의 들판 (1650)", "가상 화가 A", "가상 미술관 소장"]},
        ]
        (root / "project.json").write_text(json.dumps(pj, ensure_ascii=False, indent=2), encoding="utf-8")

        # 2. Voice -> Plan -> Validate
        print("[STEP 2] Running voice -> plan -> validate...", flush=True)
        r_voice = _run_cli("voice", "--project", str(root), "--mode", "human", timeout=60)
        assert r_voice.returncode == 0, r_voice.stderr
        r_plan = _run_cli("plan", "--project", str(root), timeout=60)
        assert r_plan.returncode == 0, r_plan.stderr
        sb_path = root / "build" / "review" / "storyboard_sheet.jpg"
        assert sb_path.exists() and sb_path.stat().st_size > 10000
        print("[PASS] plan & storyboard_sheet.jpg:", sb_path.stat().st_size, "bytes", flush=True)

        r_val = _run_cli("validate", "--project", str(root), timeout=60)
        assert r_val.returncode == 0, r_val.stdout + r_val.stderr
        print("[PASS] validate G1~G6, G8", flush=True)

        # 3. Verify all 8 shot types + subtitle scrim vs gallery_linger unobstructed check
        font_p = find_system_serif_font()
        art_imgs = {"art_01": Image.open(root / art1["image_path"]), "art_02": Image.open(root / art2["image_path"])}
        for sc in pj["scenes"]:
            fr = render_scene_frame(sc, art_imgs, (1920, 1080), 1.0, float(sc.get("duration_sec", 3.0)), font_p)
            assert fr.size == (1920, 1080)
        # Compare sc_07 (full_canvas_breathe) with and without subtitle scrim
        fr_clean = render_scene_frame(pj["scenes"][6], art_imgs, (1920, 1080), 2.0, 4.2, font_p, active_subtitle=None, scrim_alpha_t=0.0)
        fr_scrim = render_scene_frame(pj["scenes"][6], art_imgs, (1920, 1080), 2.0, 4.2, font_p, active_subtitle="자막 테스트", scrim_alpha_t=1.0)
        luma_clean = ImageStat.Stat(fr_clean.crop((0, 780, 1920, 1080)).convert("L")).mean[0]
        luma_scrim = ImageStat.Stat(fr_scrim.crop((0, 780, 1920, 1080)).convert("L")).mean[0]
        assert luma_clean > luma_scrim, f"Expected scrim darkening on subtitle frame ({luma_scrim} < {luma_clean})"
        print(f"[PASS] 8 shot types + scrim isolation (clean luma={luma_clean:.2f} > scrim luma={luma_scrim:.2f})", flush=True)

        # 3b. Dual spotlight check
        dual_sc = {
            "id": "sc_dual", "artwork_id": "art_01", "shot_type": "focus_reveal",
            "duration_sec": 2.0, "start_roi": {"vw": 1.0, "cx": 0.5, "cy": 0.5}, "end_roi": {"vw": 1.0, "cx": 0.5, "cy": 0.5},
            "spotlights": [{"x": 0.15, "y": 0.5, "r": 0.12, "delay_sec": 0.0, "fade_in_sec": 0.2}, {"x": 0.85, "y": 0.5, "r": 0.12, "delay_sec": 0.0, "fade_in_sec": 0.2}],
        }
        fr_dual = render_scene_frame(dual_sc, art_imgs, (1280, 720), 1.5, 2.0, font_p)
        l_left = ImageStat.Stat(fr_dual.crop((120, 300, 260, 420)).convert("L")).mean[0]
        l_mid = ImageStat.Stat(fr_dual.crop((580, 300, 700, 420)).convert("L")).mean[0]
        l_right = ImageStat.Stat(fr_dual.crop((1020, 300, 1160, 420)).convert("L")).mean[0]
        assert l_left > l_mid and l_right > l_mid, f"Dual spotlight expected left/right > mid ({l_left:.1f}, {l_mid:.1f}, {l_right:.1f})"
        print(f"[PASS] dual_spotlight (left={l_left:.1f}, mid={l_mid:.1f}, right={l_right:.1f})", flush=True)

        # 4. Render --draft
        print("[STEP 4] Running render --draft...", flush=True)
        t0 = time.time()
        r_draft = _run_cli("render", "--project", str(root), "--draft", timeout=180)
        t_draft = time.time() - t0
        assert r_draft.returncode == 0, r_draft.stdout + r_draft.stderr
        print(f"[PASS] render --draft in {t_draft:.2f}s", flush=True)

        # 5. Render --master --dual-master
        print("[STEP 5] Running render --master --dual-master...", flush=True)
        t1 = time.time()
        r_master = _run_cli("render", "--project", str(root), "--master", "--dual-master", timeout=180)
        t_master = time.time() - t1
        assert r_master.returncode == 0, r_master.stdout + r_master.stderr
        master_res = json.loads(r_master.stdout)
        assert Path(master_res["final"]).exists() and Path(master_res["clean_master"]).exists()
        qa = master_res["qa"]
        assert qa["ok"] is True, qa
        print(f"[PASS] render --master --dual-master in {t_master:.2f}s | {qa['dimensions']} @ {qa['fps']} | av_delta={qa['av_delta_sec']}s | LUFS={qa['loudness'].get('input_i')}", flush=True)

        # 6. Deliver + thumbnail check
        print("[STEP 6] Running deliver...", flush=True)
        r_del = _run_cli("deliver", "--project", str(root), timeout=60)
        assert r_del.returncode == 0, r_del.stderr
        thumb_p = root / "release" / "thumbnail.jpg"
        assert thumb_p.exists() and thumb_p.stat().st_size > 10000
        print("[PASS] deliver + thumbnail.jpg:", thumb_p.stat().st_size, "bytes", flush=True)

        # 7. Negative tests: G3, G4, G2, G8
        # G3a: 00:00 intertitle cover intro -> FAIL
        bad_g3a = copy.deepcopy(pj)
        bad_g3a["scenes"][0]["shot_type"] = "literary_intertitle"
        res_g3a = run_pre_render_gates(bad_g3a, root)
        assert not res_g3a["ok"] and any("G3:" in e for e in res_g3a["errors"])

        # G3b: >10s static -> FAIL
        bad_g3b = copy.deepcopy(pj)
        bad_g3b["scenes"][1]["duration_sec"] = 12.0
        bad_g3b["scenes"][1]["end_roi"] = dict(bad_g3b["scenes"][1]["start_roi"])
        res_g3b = run_pre_render_gates(bad_g3b, root)
        assert not res_g3b["ok"] and any("G3:" in e for e in res_g3b["errors"])

        # G4a: Consecutive endings -> FAIL
        bad_g4a = copy.deepcopy(pj)
        bad_g4a["scenes"][1]["units"][0]["text"] = "그림은 말한다죠"
        bad_g4a["scenes"][1]["units"][1]["text"] = "그것은 슬픔이죠"
        res_g4a = run_pre_render_gates(bad_g4a, root)
        assert not res_g4a["ok"] and any("G4:" in e for e in res_g4a["errors"])

        # G4b: Forbidden meta term -> FAIL
        bad_g4b = copy.deepcopy(pj)
        bad_g4b["scenes"][1]["units"][0]["text"] = "이 위대한 걸작을 보라"
        res_g4b = run_pre_render_gates(bad_g4b, root)
        assert not res_g4b["ok"] and any("G4:" in e for e in res_g4b["errors"])

        # G2: policy_risk_level == 2 without censor_regions -> FAIL
        bad_g2 = copy.deepcopy(pj)
        bad_g2["artworks"][0]["policy_risk_level"] = 2
        res_g2 = run_pre_render_gates(bad_g2, root)
        assert not res_g2["ok"] and any("G2:" in e for e in res_g2["errors"])

        # G8a: Forbidden BGM tag -> FAIL
        bad_g8a = copy.deepcopy(pj)
        bad_g8a["audio"]["bgm_genre_tags"] = ["trap", "horror"]
        res_g8a = run_pre_render_gates(bad_g8a, root)
        assert not res_g8a["ok"] and any("G8:" in e for e in res_g8a["errors"])

        # G8b: (Public Domain) leaked into plaque -> FAIL
        bad_g8b = copy.deepcopy(pj)
        bad_g8b["scenes"][-1]["plaque_lines"][2] = "가상 미술관 소장 (Public Domain)"
        res_g8b = run_pre_render_gates(bad_g8b, root)
        assert not res_g8b["ok"] and any("G8:" in e for e in res_g8b["errors"])

        print("[PASS] All G3, G4, G2, G8 negative gate tests", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
