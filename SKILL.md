---
name: painting-cinema-v1
version: 1.0
description: >
  명화·고미술 16:9 풀블리드 시네마 롱폼 다큐멘터리 전용 독립 엔진 (painting-cinema-v1).
  single_essay(5~8분) 및 anthology(10~16분, 작품 간 literary_intertitle 전환) 포맷을 지원하며,
  00:00 즉각 cold_open_macro 오프닝, Pillow AFFINE 서브픽셀 지터 프리 8종 시네마 카메라 샷,
  Smart Zoom Guard(2.2x 상한 + soft_spotlight), 무박스 하단 선형 스크림(#0A0A0C 0->205) 세리프 자막,
  Human-First 보컬/씬 WAV 파이프라인, 3-Bus 다중 BGM 큐시트 오디오 믹서, G1~G8 스마트 하드 게이트를 제공한다.
  Pillow + fonttools + 시스템 FFmpeg/FFprobe subprocess만 사용하며, 생성형 이미지 변형·자동 업로드·래퍼 라이브러리는 금지한다.
---

# Painting Cinema V1 — 명화·고미술 16:9 풀블리드 시네마 롱폼 엔진

명화·고미술 작품을 **16:9 풀블리드 시네마(1920×1080, 24fps/30fps)**로 해부하고 감상하는 장편 다큐멘터리 엔진이다.

## 1. 지원 포맷 (`format`)
- **`single_essay`** (권장 5~8분): 명화 1점의 철학·문학·역사적 서사를 심층 해부하는 단일 에세이.
- **`anthology`** (권장 10~16분): 하나의 질문으로 명화 3~4점을 엮는 테마 다큐멘터리. 작품과 작품 사이를 `literary_intertitle`로 전환한다.

## 2. 시네마 오프닝 & 엔딩 규격
1. **00:00 즉각 시네마 오프닝**: 정적인 무음 표지 인트로를 금지하며, `00:00`부터 `cold_open_macro` + 소설의 첫 문장 같은 역설 훅으로 즉시 진입한다.
2. **엔딩 `gallery_linger` + 3줄 명판**: 최종 엔딩 직전 `full_canvas_breathe`(`4.0~7.0초`, 무자막·무내레이션 원화 감상 + 음악 여운) 후, 웜 화이트(`#F7F5F0`) 또는 다크 시네마(`#0B0B0D`) 3줄 세리프 엔딩 명판을 출력한다. 이미지 내 `(Public Domain)`, `(CC0)` 등 법무·권리 괄호 텍스트는 자동 제거하고 설명란(`description.txt`)으로 이관한다.

## 3. 표준 CLI 워크플로우
```bash
python scripts/pipeline.py doctor
python scripts/pipeline.py init --project <dir> --format single_essay
python scripts/pipeline.py acquire --project <dir> --url <src_url>
python scripts/pipeline.py voice --project <dir> --mode human
python scripts/pipeline.py plan --project <dir>
python scripts/pipeline.py validate --project <dir>
python scripts/pipeline.py render --project <dir> --draft
python scripts/pipeline.py render --project <dir> --master --dual-master
python scripts/pipeline.py deliver --project <dir>
```

## 4. 레퍼런스 문서
- 카메라 문법·8종 샷·Smart Zoom Guard: `references/camera-grammar.md`
- 문학성·페이싱·Anti-Docent 규칙·G1~G8 게이트: `references/literary-and-pacing.md`
- Human-First 보이스 & 3-Bus 오디오 믹서: `references/audio-human-first.md`
