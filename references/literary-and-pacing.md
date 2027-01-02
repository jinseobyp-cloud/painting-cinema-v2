# Literary & Pacing — 서사 문체 · 호흡 · G1~G8 스마트 하드 게이트

## 1. 문학적 문체 헌장 (Anti-Docent)
- 동일 종결어미(특히 `~죠`, `~입니다`, `~네요`) **2회 이상 연속 금지**.
- 메타 평가어(`걸작`, `명작`, `대작`, `전설`, `위대한`, `놀라운`, `천재적`, `숨겨진 비밀`, `충격적인`) **전면 금지**.
- 챕터 및 작품 간 전환은 `literary_intertitle` 또는 정서적 호흡(`dip_to_black`, `cross_dissolve`)으로 연결한다.

## 2. G1 ~ G8 스마트 하드 게이트 (`qa_gates.py`)
- **G1 (무결성 & 폰트 커버리지)**: `fonttools` 기반 Tofu(결락 글리프) 0개, 캔버스·fps 정합성 검증.
- **G2 (저작권 & 위험 원화 블러)**: `evidence/` 4중 권리 기록 및 `policy_risk_level == 2` 원화의 `censor_regions` 가우시안 블러 적용 필수 검증.
- **G3 (시네마 오프닝 & 모션 정체 차단)**: `00:00` 정적 무음 표지 인트로 금지(`cold_open_macro` 또는 모션 시작 필수), 10초 초과 무변화 정체 샷 차단.
- **G4 (문학성 Anti-Docent)**: 동일 종결어미 2연속 및 메타 평가어 포함 시 `FAIL`.
- **G5 (Smart Zoom Guard)**: 유효 배율 `<= 2.2x` 클램핑 준수 검증.
- **G6 (자막 안전 여백 & 스크림 격리)**: 유효 폭 `<= 72%`, 최대 2줄, 무자막 구간 하단 스크림 0% 확인.

## 3. 넷플릭스 다큐식 자막 호흡 공식 (V2 기본 영구 규칙)
- 상수: `LEAD_IN = 0.08`, `FADE_IN = 0.12`, `LINGER = 0.20`, `FADE_OUT = 0.28`, `BREATH_GAP = 0.45`
- **등장**: `sub_start = max(0.0, voice_start - 0.08)` / 페이드인 `0.12초`(120ms)
- **퇴장**: `voice_end` 후 `0.20초` 여운 유지 → `0.28초`(280ms) 페이드아웃 (기본 `sub_end = voice_end + 0.48초`)
- **숨 고르기 & 겹침 방지 (`gap = next_voice_start - prev_voice_end`)**:
  - `gap >= 0.45초`: 억지 연장 없이 기본 퇴장 공식으로 자연스럽게 퇴장, 다음 자막 등장(`next_voice_start - 0.08초`) 전까지 빈 화면 유지 (`prev_sub_end <= next_sub_start` 상한 클램핑).
  - `gap < 0.45초`: `prev_sub_end`를 `next_sub_start` 직전으로 자동 단축(clamp)하고, 남은 시간에 맞춰 `fade_out` 길이를 비례 축소.
- **G7 (오디오 라우드니스 & A-V 동기)**: `-16.0 LUFS (±1.5 LU)`, True Peak `<= -1.0 dBTP`, 영상/오디오 길이 차 `<= 0.15s`.
- **G8 (BGM 무드 & 명판 순수성)**: 18종 금지 BGM 태그(`trap`, `hiphop_808`, `drill`, `edm_drop`, `glitch_synth`, `cyberpunk`, `heavy_percussion`, `horror`, `thriller`, `dissonant`, `dissonant_drone`, `dark_drone`, `ominous_drone`, `siren`, `suspense`, `tension_strings`, `scary`, `terror`) 차단 및 화면/명판 내 `(Public Domain)`, `(CC0)` 등 법무 괄호 잔존 차단.
