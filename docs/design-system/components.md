# 공통 컴포넌트

스타일은 [`shared/design/siws.css`](../../shared/design/siws.css)에 있다. 새 UI는 아래 클래스를 쓰고, 기존 페이지의 같은 역할 클래스는 토큰으로 맞춘 뒤 다음 수정 때 공통 클래스로 옮긴다.

| 컴포넌트 | 클래스·마크업 | 규칙 |
| --- | --- | --- |
| Header | `body > header.siws-header` | 고정, `--siws-header-h`. 좌측 `.hoon-lockup`, 가운데 `nav.siws-nav`, 우측 `.siws-session`. 기존 페이지의 `.hoon-account`, `#session-bar`, `#header-account`도 같은 칸에 놓인다. |
| Navigation | `nav.siws-nav a[aria-current=page]` | 모든 화면이 같은 다섯 항목을 같은 순서로 둔다: 포털 홈 · 생산 관제 · 생산관리 ERP · 디지털 트윈 · 야드 셔틀(`tools/verify design`이 확인). 야드 지도는 포털 홈과 생산 관제에서 들어간다. 현재 화면은 `aria-current="page"`. 900px 이하는 아이콘을 숨기고, 640px 이하는 둘째 줄로 내려 가로 스크롤한다. |
| Sidebar | ERP `.erp-side > #tabs .nav-group`, `.nav-items button[aria-pressed]`, `.nav-count[data-tone]` | 선택 항목은 `--siws-action-selected` 배경과 왼쪽 3px 액션 선. 그룹 머리는 아이콘 + 12px 보조 텍스트이고 접힌다. 미처리 건수 배지는 warning·danger 색. |
| Theme switch | `.siws-header-end > details.siws-theme` (`/design/siws-theme.js`가 생성) | 헤더 오른쪽, 계정 앞. ☀/☾ 아이콘 + 현재 선택(900px 이하 아이콘만). 라이트 · 다크 · 시스템 설정 따르기, 선택은 `shipyard-theme`에 저장되고 다른 탭·OS 변경을 따른다. 스크립트 색을 쓰는 화면은 `siws-themechange` 이벤트를 받는다. |
| Session | `.siws-session`, `.siws-session-action`, `.siws-account-panel` | 로그인 전 `로그인` 링크, 로그인 후 이름 + 펼침 메뉴. 로그아웃은 패널 안 위험 색 버튼. |
| Button | `.siws-btn`, `--secondary`, `--ghost`, `--danger`, `--sm`, `--icon` | 화면 영역마다 기본(채움) 버튼은 하나만 둔다. 높이 40px(터치 44px), 아이콘 16px. 눌림은 1px 이동. |
| Input / Select | `.siws-input`, `.siws-select` | 40px, 포커스 시 액션 테두리 + 3px 옅은 링. 오류는 `aria-invalid="true"`와 설명 텍스트. |
| Search | `.siws-search > svg + .siws-input` | 돋보기는 왼쪽 안쪽. 결과 없음은 Empty State로 표시한다. |
| Filter | `.siws-filter-bar`, `.siws-chip[aria-pressed]` | 칩은 토글 필터, 열 필터는 표 머리의 `.filter-btn`(ERP). |
| Table | `.siws-table-wrap > table.siws-table` | 40px 행, 고정 머리, 숫자 열 `.num` 오른쪽 정렬, 선택 행 `aria-selected`. 정렬은 `th[aria-sort]`. |
| Card | `.siws-card`, `--interactive` | 12px 반경, 1px 선, `shadow-xs`. 클릭 카드만 호버 그림자. |
| Status Badge | `.siws-badge[data-tone]` | tone: success, warning, danger, info, neutral, sim. 점 + 텍스트. ERP `.pill[data-tone]`은 점 대신 tone별 아이콘(체크·시계·경고·점)을 쓴다. |
| Modal | `dialog.siws-modal` 또는 `.siws-backdrop + .siws-modal` | 16px 반경, `shadow-lg`, `pop-in`. Esc와 바깥 클릭으로 닫는다. |
| Drawer | `.siws-drawer[data-open]` | 헤더 아래 오른쪽에서 슬라이드, 최대 420px. |
| Tooltip | `.siws-tooltip` | 어두운 HUD 바탕, 12px, 포인터 이벤트 없음. |
| Toast | `.siws-toast-region > .siws-toast[data-tone]` | 오른쪽 아래, 왼쪽 4px 의미 색 선. 오류 토스트는 자동으로 닫지 않는다. |
| Loading | `.siws-spinner` | 버튼 안에서는 라벨을 유지하고 스피너를 앞에 둔다. |
| Skeleton | `.siws-skeleton` | 300ms 이상 걸리는 첫 조회에만 쓴다. 갱신 중에는 기존 데이터를 유지한다. |
| Empty / Error | `.siws-empty`, `.siws-error` | 제목 한 줄 + 다음 행동 한 줄(+ 버튼). 오류는 원인과 재시도 방법을 함께 적는다. |
| Map Marker | `.siws-marker`, `--stop`, `--origin`, `--destination`, `--vehicle`, `--siws-marker-color` | 흰 테두리 2px, 등장은 `marker-in`. 노선 색은 `--siws-marker-color`로 넘긴다. |
| Floating Panel | `.siws-floating`, `--dark` | 지도·3D 위 패널. 밝은 유리 또는 어두운 HUD, 16px 반경, `shadow-float`, `z-map-ui`. |

## 상태 표현

| 의미 | 토큰 | 예 |
| --- | --- | --- |
| 정상·완료 | success | 운행 중, 탑재 완료, 검사 합격 |
| 주의·예측 | warning | 지연 예측, 점검 예정, 가정값 |
| 위험·지연 | danger | 계획 대비 지연, 통행 금지, 오류 |
| 정보·계획 | info / plan | 계획 일정, 안내 |
| 대기·미확인 | neutral | 대기, 데이터 없음 |
| 시뮬레이션 | sim | 시뮬레이션 결과, 가상 재생 |

계획과 실적은 항상 구분한다. 계획은 `plan`(회색 파랑), 실적은 `done`, 예측은 `forecast`, 지연은 `late`로 표시한다.
