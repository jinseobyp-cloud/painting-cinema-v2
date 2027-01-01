# Camera Grammar — 16:9 풀블리드 시네마 모션 규격

## 1. 서브픽셀 지터 프리 모션
- 마스터 캔버스: `1920×1080` (`24fps` 기본, `30fps` 설정 가능), 드래프트: `960×540` (`12fps`).
- 모든 카메라 워킹은 FFmpeg `zoompan`을 사용하지 않고 Pillow `Image.transform(..., Image.Transform.AFFINE, resample=Image.Resampling.BICUBIC)` 부동소수점 서브픽셀 보간 + `cubic_in_out` / `sine_in_out` 이징으로 렌더링한다.

## 2. 8종 전용 시네마 샷 (`shot_type`)
1. `cold_open_macro`: `00:00` 즉각 클로즈업 + 느린 드리프트.
2. `slow_push_in` / `slow_pull_out`: 시작 ROI(`start_roi`)에서 종료 ROI(`end_roi`)로 부드러운 줌 인/아웃.
3. `pan_traverse`: 가로형/대각선 화폭을 가로지르는 시네마 팬.
4. `vertical_tilt`: 세로형 명화를 16:9 가로 폭에 꽉 채워 상하로 유영하는 틸트.
5. `focus_reveal`: 풀블리드 화폭 위에서 `delay_sec` 이후 `fade_in_sec` 동안 무테두리 `soft_spotlight`가 점등·유지/해제되는 핀조명 샷.
6. `full_canvas_breathe`: `#0B0B0D` 딥 벨벳 배경 위에 원화 전체(`contain`, 미세 비네팅) + `1.00 -> 1.03` 미세 호흡 줌(양옆 블러 채우기 금지).
7. `diptych_cinema`: 2작품 비교 전용(테두리 박스 없이 좌/우 극장형 배치 + `active_side` 조명 전환).
8. `literary_intertitle`: 챕터 전환/엔딩 시네마 인터타이틀(`fade_in`/`hold`/`fade_out`) 및 3줄 세리프 명판.

## 3. Smart Zoom Guard
- 요청 ROI의 업스케일 배율이 `2.2x`를 초과하면 분할 레이아웃으로 폴백하지 않고, 타겟 중심을 유지한 채 `2.2x` 안전 반경으로 클램핑 + 선택적 `soft_spotlight`로 풀블리드를 유지한다.

## 4. 경계 없는 시네마 자막 & 자동 스크림
- 사각형 자막 박스 금지. 자막이 활성화된 프레임에만 하단 `y = 0.72 ~ 1.00` 선형 암부 그라데이션(`#0A0A0C`, `alpha: 0 -> 205`)을 `0.25s` 페이드 인/아웃으로 합성한다.
- 무자막 구간(`gallery_linger` 등)은 원화 픽셀을 100% 무가림으로 보존한다.
- 폰트: 세리프(`46px` @ 1080p), 좌우 안전 여백 `14%`(유효 폭 `72%`), `font.getlength()` 실측 어절 줄바꿈 최대 2줄, `1.8px` 외곽선 + 2패스 소프트 그림자, `[gold]`(`#FFC947`) / `[red]`(`#FF6B63`) / `[blue]`(`#7EC8FF`) 강조색 + 붉은 배경 위 `[red]`→`[gold]` 자동 치환.
