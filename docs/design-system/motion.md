# 모션

## 토큰

| 토큰 | 값 | 용도 |
| --- | --- | --- |
| `--siws-dur-instant` | 80ms | 눌림, 토글 |
| `--siws-dur-fast` | 150ms | 호버, 포커스, 드롭다운, 툴팁 |
| `--siws-dur-base` | 240ms | 패널·모달 등장, 마커 등장, 토스트 |
| `--siws-dur-slow` | 400ms | 드로어, 사이드 패널 접기, 경로 그리기 |
| `--siws-dur-camera` | 650ms | 지도·3D 카메라 이동 |
| `--siws-ease-standard` | `cubic-bezier(.2,0,0,1)` | 상태 변화(색, 테두리) |
| `--siws-ease-out` | `cubic-bezier(.2,.8,.2,1)` | 등장 |
| `--siws-ease-in-out` | `cubic-bezier(.65,0,.35,1)` | 카메라, 위치 이동 |
| `--siws-ease-emphasis` | `cubic-bezier(.34,1.56,.64,1)` | 도착·완료 같은 한 번의 강조 |

`prefers-reduced-motion: reduce`에서는 모든 지속 시간이 1ms가 되고 반복 애니메이션이 한 번만 돈다. JS 모션은 `apps/portal/nav/motion.js`의 `reducedMotion`을 따른다. Unity는 `transition-duration` 0.12~0.15s를 같은 단계로 본다.

## 상황별 규칙

| 상황 | 규칙 |
| --- | --- |
| 버튼·호버 | 배경·테두리 색만 `fast`. 크기나 위치를 바꾸지 않는다. 눌림은 1px 이동. |
| 패널 등장·사라짐 | opacity + 4~14px 이동, `base`/`out`. 사라질 때는 등장보다 짧게. |
| 모달 | 배경 fade + 카드 `pop-in`. 닫을 때 애니메이션 없이 즉시 닫아도 된다. |
| 카메라 이동 | `camera`/`in-out`. 사용자가 끌기 시작하면 즉시 멈추고 제어권을 넘긴다. 연속 선택 시 이전 이동을 취소한다. |
| 지도 마커 등장 | `marker-in`(scale .6 → 1) `base`. 한 번에 많은 마커가 생기면 묶어서 한 번만. |
| 경로 표시 | 선 길이 기준 `slow` 그리기 한 번. 이후 반복 흐름 애니메이션은 안내 중인 구간에만. |
| 객체 선택·강조 | 외곽선·윤곽 색 변경은 즉시, 강조 펄스는 한 번. 선택 해제 시 원래 상태로 즉시. |
| 로딩 | 300ms 미만은 표시하지 않는다. 이후 스피너 또는 Skeleton. 결과가 오면 교체만 하고 튀는 모션을 넣지 않는다. |
| 페이지 전환 | 헤더는 고정, 본문만 바뀐다. 전체 화면 전환 애니메이션은 쓰지 않는다. |

## 성능

- `transform`과 `opacity`만 애니메이션한다. `width`, `height`, `top`, `box-shadow`의 반복 애니메이션은 쓰지 않는다(그리드 열 접기처럼 한 번만 일어나는 레이아웃 전환은 예외).
- 차량 이동은 `requestAnimationFrame` 한 루프(`onFrame`)에서 위치만 갱신한다. 프레임마다 DOM이나 SVG 전체를 다시 만들지 않는다.
- 보이지 않는 탭에서는 루프를 멈춘다. 3D 장면은 상태가 바뀐 객체만 갱신한다.
- 무한 반복 애니메이션은 실시간 표시(라이브 점, 현재 위치 펄스)에만 쓴다.
