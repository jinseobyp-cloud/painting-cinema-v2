# Painting Cinema V1 — Standalone Package

명화·고미술 16:9 풀블리드 시네마 롱폼 다큐멘터리(`single_essay` / `anthology`) 제작 엔진 `painting-cinema-v1`의 독립 실행형(Standalone) 배포 패키지입니다.

## 1. 사전 요구 사항 (다른 PC)
1. **Python 3.10 이상** (PATH 등록 권장)
2. **FFmpeg / FFprobe** (시스템 PATH에 `ffmpeg`, `ffprobe` 등록 필수)
   - Windows: `winget install Gyan.FFmpeg` 또는 https://www.gyan.dev/ffmpeg/builds/
   - macOS: `brew install ffmpeg`
   - Linux (Ubuntu/Debian): `sudo apt install ffmpeg`

## 2. 설치 (원클릭)
압축 해제 후 `painting-cinema-v1` 폴더 안에서 실행하세요.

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

## 3. CLI 사용법
```bash
python scripts/pipeline.py doctor
python scripts/pipeline.py init --project ./my_project --format single_essay
python scripts/pipeline.py acquire --project ./my_project --url <src_url>
python scripts/pipeline.py voice --project ./my_project --mode human
python scripts/pipeline.py plan --project ./my_project
python scripts/pipeline.py validate --project ./my_project
python scripts/pipeline.py render --project ./my_project --draft
python scripts/pipeline.py render --project ./my_project --master --dual-master
python scripts/pipeline.py deliver --project ./my_project
```

## 4. Antigravity 스킬로 등록해 사용하려면
이 폴더(`painting-cinema-v1/`) 전체를 대상 PC의 `~/.agents/skills/painting-cinema-v1/` (Windows: `C:\Users\<사용자명>\.agents\skills\painting-cinema-v1\`)에 복사하면 Antigravity 에이전트 스킬로도 바로 인식됩니다.

## 5. 포함 내역
- `scripts/` — 전체 파이프라인 (`pipeline.py`, `audio_mixer.py`, `camera_engine.py`, `renderer.py`, `qa_gates.py`, `timeline_engine.py`, `voice_pipeline.py`, `thumbnail_builder.py`, `acquire.py`, `core_utils.py`)
- `assets/fonts/NotoSerifKR-SemiBold.ttf` — 내장 한국어 세리프 폰트
- `references/` — 카메라 문법, 문학성·페이싱, 3-Bus 오디오 레퍼런스
- `tests/` — 단위 테스트
- `SKILL.md` — 스킬 명세서
