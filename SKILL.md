---
name: painting-cinema-v2
version: 2.0
description: >
  명화·고미술 16:9 풀블리드 시네마 롱폼 다큐멘터리 전용 독립 공용 엔진 (painting-cinema-v2, 한국어·일본어 지원).
  single_essay(5~8분) 및 anthology(10~16분, 작품 간 literary_intertitle 전환) 포맷을 지원하며,
  이중 대본 매핑(Dual-Script Mapping: TTS 발음용/화면 자막용 1:1 매핑),
  2단계 무음 바닥(-40dB) 스냅 절단 + 챕터별 경량 stable-ts 강제 정렬(int8, workers=1, gc.collect),
  자막 정중앙 정렬 및 최대 2줄 제한(수동 \n 존중), 넷플릭스 다큐식 자막 호흡 공식(LEAD_IN=0.08/FADE_IN=0.12/LINGER=0.20/FADE_OUT=0.28/BREATH_GAP=0.45),
  5대 자동 품질 검사(Pre-flight Check) 관문을 영구 탑재한다.
  기존 V1의 Pillow AFFINE 카메라 8종, Smart Zoom Guard, 무박스 선형 스크림, 3-Bus 오디오 믹서를 계승하며
  painting-cinema-v1은 일체 수정하지 않고 완전 독립 구동한다.
---

# Painting Cinema V2 — 명화·고미술 16:9 풀블리드 시네마 롱폼 엔진 (한국어·일본어 공용)

명화·고미술 작품을 **16:9 풀블리드 시네마(1920×1080, 24fps/30fps)**로 해부하고 감상하는 장편 다큐멘터리 영구 엔진 `painting-cinema-v2`이다.

## 1. V2 영구 탑재 핵심 기능
1. **이중 대본 매핑 (Dual-Script Mapping)** — `scripts/v2/dual_script_v2.py`
   - **(A) TTS 발음용 대본**: 괄호/특수기호(`『』`, `「」`, `《》` 등) 100% 제거, 숫자·고유명사를 실제 읽는 발음(히라가나/한글)으로 치환, 챕터 사이 빈 줄 2줄(`\n\n\n`) 삽입.
   - **(B) 화면 자막용 대본**: 원본 한자, 아라비아 숫자(`1849年` 등), 겹낫표(`『』`) 그대로 유지.
   - `stable-ts` 강제 정렬은 반드시 **(A)**로 실행하고 타임스탬프만 **(B)**에 1:1로 입힌다.
2. **2단계 굵은 절단 → 정밀 강제 정렬** — `scripts/v2/chapter_cut_v2.py`, `scripts/v2/align_v2.py`
   - **1차 굵은 절단**: 통짜 마스터 오디오의 챕터 경계 주변에서 완전 무음 바닥(`<= -40 dB`)으로 절단 지점을 스냅(Snap)해 1~2분짜리 챕터 WAV로 분할(말꼬리 절단 방지).
   - **2차 정밀 정렬**: 경량 설정(`int8`, `cpu_threads=1`, `num_workers=1`)의 `stable-ts` `model.align()`을 챕터별로 독립 실행해 오차 누적을 0으로 유지. 챕터마다 캐시 저장 및 `gc.collect()` 수행.
3. **넷플릭스 다큐식 자연스러운 자막 호흡 공식 (기본 영구 규칙)** — `scripts/v2/align_v2.py`, `scripts/renderer.py`
   - 기본 상수: `LEAD_IN = 0.08`, `FADE_IN = 0.12`, `LINGER = 0.20`, `FADE_OUT = 0.28`, `BREATH_GAP = 0.45`
   - **등장 (선행 + 단단한 페이드인)**: `sub_start = max(0.0, voice_start - 0.08)`, 페이드인 `0.12초`(120ms).
   - **퇴장 (짧은 여운 + 스르르 페이드아웃)**: `voice_end` 후 `0.20초` 동안 완전 불투명 여운 유지 후 `0.28초`(280ms) 부드럽게 페이드아웃(기본 `sub_end = voice_end + 0.48초`).
   - **문장 사이 숨 고르기 & 겹침 방지 (`gap = next_voice_start - prev_voice_end`)**:
     - `gap >= 0.45초`: 이전 자막을 억지로 연장하지 않고 기본 퇴장 공식대로 자연스럽게 사라지게 하여 다음 자막 등장 전까지 화면을 비워둔다(`prev_sub_end <= next_sub_start` 상한 클램핑).
     - `gap < 0.45초`: `prev_sub_end`를 `next_sub_start`(= `next_voice_start - 0.08초`)로 자동 단축(clamp)하고, 남은 시간에 맞춰 `fade_out` 길이를 비례 축소한다.
4. **자막 정중앙 정렬 및 최대 2줄 제한**
   - 화면 하단 정중앙 정렬, 명시적 줄바꿈(`\n`) 존중, 최대 **2줄** 제한.
5. **렌더링 전 5대 자동 품질 검사 (Pre-flight Check)** — `scripts/v2/preflight_v2.py`
   - ① 자막 줄 수 100% 일치 (누락 0건)
   - ② 자막 간 시간 겹침 0건
   - ③ 챕터 오디오 길이와 자막 종료 시각 일치 (마지막 챕터 엔딩 여운/무음 엔딩 카드 최대 `12.0초` 허용)
   - ④ 말속도 이상치 검사 (`1.5 ~ 10.0자/초`)
   - ⑤ 절단면 `0.05초` 무음 확인 (`<= -40 dB`)
   - 1개라도 `FAIL`이면 렌더링을 즉시 차단한다.
6. **나레이션 어미·첫음 명료도 보강 (다이나믹스 안정화, 기본 영구 규칙)** — `scripts/audio_mixer.py`, `scripts/voice_pipeline.py`
   - TTS 신규 생성 없이 기존 오디오 트랙 후처리(Bus 1)에만 FFmpeg 필터 적용:
     `acompressor=threshold=-20dB:ratio=2.5:attack=5:release=120:makeup=2dB,equalizer=f=3000:t=q:w=1.2:g=2`
   - 클립 무음 트림 여유(padding): 앞쪽 최소 `0.05초` (`CLIP_HEAD_PAD_SEC`), 끝쪽 최소 `0.15초` (`CLIP_TAIL_PAD_SEC`) 확보.
   - 클립 시작 페이드인: `0.01초`(10ms) 이하(`CLIP_START_FADE_IN_SEC = 0.01`)로 최소화해 첫 자음 어택 보호.

## 2. 지원 포맷 (`format`)
- **`single_essay`** (권장 5~8분): 명화 1점의 철학·문학·역사적 서사를 심층 해부하는 단일 에세이.
- **`anthology`** (권장 10~16분): 하나의 질문으로 명화 3~7점을 엮는 테마 다큐멘터리. 작품과 작품 사이를 `literary_intertitle`로 전환한다.

## 3. 시네마 오프닝 & 엔딩 규격
1. **00:00 즉각 시네마 오프닝**: 정적인 무음 표지 인트로를 금지하며, `00:00`부터 `cold_open_macro` + 소설의 첫 문장 같은 역설 훅으로 즉시 진입한다.
2. **엔딩 `gallery_linger` + 3줄 명판**: 최종 엔딩 직전 `full_canvas_breathe`(`4.0~7.0초`, 무자막·무내레이션 원화 감상 + 음악 여운) 후 3줄 세리프 엔딩 명판을 출력한다.

## 4. 표준 CLI 워크플로우
### V2 1~3단계 (이중 대본 → 2단계 절단/정렬 → 5대 품질 검사)
```bash
python -m scripts.v2.pipeline_v2 \
  --timeline <timeline.json> \
  --voice <master_voice.wav> \
  --work <work_dir> \
  --lang ja \
  --model small \
  --align-and-check
```

### 기본 코어 CLI (V1 계승)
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

## 5. 레퍼런스 문서
- 카메라 문법·8종 샷·Smart Zoom Guard: `references/camera-grammar.md`
- 문학성·페이싱·Anti-Docent 규칙·G1~G8 게이트: `references/literary-and-pacing.md`
- Human-First 보이스 & 3-Bus 오디오 믹서: `references/audio-human-first.md`
