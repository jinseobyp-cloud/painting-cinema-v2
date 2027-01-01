# Painting Cinema V2 — Standalone Package

명화·고미술 16:9 풀블리드 시네마 롱폼 다큐멘터리(`single_essay` / `anthology`, 한국어·일본어 공용) 제작 엔진 **`painting-cinema-v2`**의 독립 실행형(Standalone) 배포 패키지입니다.

## 1. V2 주요 업그레이드
- **이중 대본 매핑(Dual-Script Mapping)**: `(A)` TTS 발음용 대본 / `(B)` 화면 자막용 대본 1:1 매핑
- **2단계 무음 절단 + `stable-ts` 강제 정렬**: `-40dB` 무음 바닥 스냅 분할 후 챕터별 경량(`int8`, `workers=1`) 강제 정렬
- **자막 종료 여운(Tail Hold) & 정중앙 최대 2줄 정렬**: 가독성 향상 및 깜빡임 방지
- **5대 자동 품질 검사(Pre-flight Check)**: 누락, 겹침, 챕터 종료 일치, 말속도 이상치, 절단면 `0.05초` 무음 검증

## 2. 사전 요구 사항 (다른 PC)
1. **Python 3.10 이상** (PATH 등록 권장)
2. **FFmpeg / FFprobe** (시스템 PATH에 `ffmpeg`, `ffprobe` 등록 필수)
   - Windows: `winget install Gyan.FFmpeg` 또는 https://www.gyan.dev/ffmpeg/builds/
   - macOS: `brew install ffmpeg`
   - Linux (Ubuntu/Debian): `sudo apt install ffmpeg`

## 3. 설치 (원클릭)
저장소를 내려받은 뒤 `painting-cinema-v2` 폴더 안에서 실행하세요.

- **Windows**: `setup.bat` 실행
- **macOS / Linux**: `bash setup.sh` 실행

수동 설치 시:
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python scripts/pipeline.py doctor
```

## 4. V2 파이프라인 실행법
```bash
python -m scripts.v2.pipeline_v2 \
  --timeline ./my_project/timeline.json \
  --voice ./my_project/master_voice.wav \
  --work ./work/my_project \
  --lang ja \
  --model small \
  --align-and-check
```

## 5. Antigravity 스킬로 등록해 사용하려면
이 폴더(`painting-cinema-v2/`) 전체를 대상 PC의 `~/.agents/skills/painting-cinema-v2/` (Windows: `C:\Users\<사용자명>\.agents\skills\painting-cinema-v2\`)에 복사하면 Antigravity 에이전트 스킬로 바로 인식됩니다.

## 6. 포함 내역
- `scripts/v2/` — V2 핵심 모듈 (`dual_script_v2.py`, `chapter_cut_v2.py`, `align_v2.py`, `preflight_v2.py`, `pipeline_v2.py`)
- `scripts/` — 코어 파이프라인 (`pipeline.py`, `audio_mixer.py`, `camera_engine.py`, `renderer.py`, `qa_gates.py`, `timeline_engine.py`, `voice_pipeline.py`, `thumbnail_builder.py`, `acquire.py`, `core_utils.py`)
- `assets/fonts/NotoSerifKR-SemiBold.ttf` — 내장 한국어 세리프 폰트
- `references/` — 카메라 문법, 문학성·페이싱, 3-Bus 오디오 레퍼런스
- `tests/` — 단위 테스트
- `SKILL.md` — V2 스킬 명세서
