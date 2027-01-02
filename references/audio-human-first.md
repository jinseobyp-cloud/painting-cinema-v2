# Audio Human-First — 보이스 파이프라인 & 3-Bus 오디오 믹서

## 1. 보이스 모드 (`voice_mode`)
- **`human` (1순위 메인)**: 직접 녹음/성우 WAV 임포트. 문장 단위(`unit`)뿐 아니라 **씬/문단 단위 WAV(`scene_audio`)** 임포트를 지원한다. FFmpeg 무음 트리밍·자연 호흡 패딩(`pause_after_sec`) 및 음절 길이 비례(또는 명시적 `cue_offsets_sec`)로 자막 타이밍을 자동 배분한다.
- **`scratch` (대본/리듬 테스트용)**: 로컬 `edge-tts` 또는 Azure REST(또는 오프라인 테스트 합성 WAV)로 빠른 가녹음 WAV 생성(`--sample-units 3` 지원).

## 2. 타임라인 단일 진실 원천 (`timeline_engine.py`)
- 모든 WAV를 `48kHz` 기준으로 실측해 `24fps`(2,000 샘플/프레임) 정수 프레임 단위 `timeline.json` + `captions.srt` + `captions.ass` + `chapters.txt`를 생성한다.

## 3. 3-Bus 원패스 FFmpeg 믹서 (`audio_mixer.py`)
- **Bus 1 (보컬/내레이션)**: `highpass=f=80`, 어미·첫음 명료도 보강 필터(`acompressor=threshold=-20dB:ratio=2.5:attack=5:release=120:makeup=2dB,equalizer=f=3000:t=q:w=1.2:g=2`), 시작 페이드인 `<= 0.01s`(10ms), `loudnorm=I=-16:TP=-1.5:LRA=11` 적용.
- **클립 무음 트림 여유 (`voice_pipeline.py`)**: 앞쪽 최소 `0.05s` (`CLIP_HEAD_PAD_SEC`), 끝쪽 최소 `0.15s` (`CLIP_TAIL_PAD_SEC`) 확보, 시작 페이드인 `0.01s`.
- **Bus 2 (다중 BGM 큐시트)**: 타임라인 구간별 다중 BGM 배치, 트랙 간 `acrossfade=d=3.0`, 기본 `-18dB`, Bus 1 사이드체인 덕킹(`sidechaincompress=threshold=0.02:ratio=4.2:attack=80:release=700`), 엔딩 `2.8s` 지수 페이드아웃(`curve=exp`).
- **Bus 3 (절제된 Foley SFX)**: `paper_turn`, `brush_stroke`, `distant_bell`, `room_tone` 등 `adelay` 배치, `lowpass=f=4500`, 볼륨 상한 `0.35`.
- 최종 출력: AAC `192k`, `48kHz`, stereo (`-16.0 LUFS`).
