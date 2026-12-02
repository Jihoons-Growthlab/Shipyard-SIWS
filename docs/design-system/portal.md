# Portal

대상: `apps/portal/index.html`(로그인·홈), `control.html`(생산 관제), `map.html`(야드 지도·장비 모니터링), `equipment-alerts.html`(설비 이상 알림), `process-guide.html`.

## 브랜드와 진입

- 헤더 왼쪽은 HOON 워드마크(아이콘 + 필기체 `oon`) + `HEAVY INDUSTRIES` 락업이다. 아이콘은 SVG `#hoon-ink` 필터로 브랜드 잉크색이 된다. 헤더가 있는 페이지는 이 필터 정의를 포함해야 한다.
- 로그인은 헤더 없는 분할 화면이다. 왼쪽은 야드 사진 위 SIWS 이름과 설명, 오른쪽은 로그인 카드(48px 입력, 50px 제출 버튼, Caps Lock 경고, 상태 메시지). ERP 로그인도 같은 구조를 쓴다.
- 홈은 ① 운영 요약(모니터 카드 + 지표) ② 서비스 카드 격자 순서다. 서비스 카드는 표지 이미지 146px + 아이콘·이름·설명 + 화살표. 카드 전체가 링크다.

## 규칙

- 서비스 카드는 `auto-fill, minmax(245px, 1fr)` 격자. 호버 시 테두리 `action-border-strong` + `shadow-sm` + 표지 이미지 1.025배 확대(`slow`). 위치를 띄우지 않는다.
- 지표 숫자는 `tabular-nums`. 값이 없으면 `—`를 표시하고 0으로 채우지 않는다.
- 생산 관제의 계획·예측·완료·지연·시뮬레이션은 `plan / forecast / done / late / sim` 토큰을 쓴다.
- 야드 지도의 시설 종류 색은 `--siws-facility-*`이다. 같은 종류는 Twin과 같은 색 계열을 쓴다.
- 지도 본문 높이는 `calc(100dvh - var(--siws-header-h))` 기준이다.
- 설비 이상 알림은 업무 화면 밀도를 따른다: 요약 카드 4개(누르면 필터) → 상태·유형 칩과 검색 → `siws-table` 목록 → 오른쪽 `siws-drawer` 상세 → `siws-modal` NCR 초안. 심각도는 `danger`(위험)·`warning`(경고)·`neutral`(해소)에 아이콘과 글자를 함께 쓰고, 훈련·모의 계측은 `sim` 배지다. 위험 알림 토스트는 자동으로 닫지 않는다. 720px 이하에서 표 행은 카드형으로 바뀐다.
- 계측 추이 그래프는 한 계열 선(`--siws-action`, 2px)과 기준선(`--siws-danger-solid` 점선), 알림 구간(`--siws-warning-bg`), 10초 이상 공백(`--siws-neutral-bg`)만 쓴다. 범례 대신 제목이 계열을 밝히고, 십자선 툴팁과 `aria-label` 요약을 둔다.

## 정리 상태

- 헤더·내비게이션·락업 CSS는 공통 파일로 옮겼다. 각 페이지에는 계정 메뉴처럼 페이지 고유 부분만 남아 있다.
- 페이지 CSS의 브랜드·무채색·의미 색 값은 토큰으로 바꿨다. `index.html`에는 예전 디자인 단계에서 덮어쓴 규칙이 아직 남아 있다(최종 값은 맨 아래 정렬 블록이 정한다). 다음 Portal 화면 작업 때 위쪽 죽은 규칙을 지운다.
