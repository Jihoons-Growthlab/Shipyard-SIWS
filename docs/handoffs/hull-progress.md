# 호선 진척 대시보드 인수인계

## 작업 범위

- 브랜치 `feature/hull-progress`, 기준 커밋 `638a2b4`.
- 새 ERP 읽기 모듈, 집계 테스트, 포털 페이지를 추가했다.
- ERP API와 포털 진입을 이 브랜치에서 연결했다. 운영 브랜치와 실행 중인 서버에는 반영하지 않았다.

## 집계 계약

API 주소는 `GET /api/hull_progress_dashboard`다. 응답은 `{as_of, hulls}`이며, 각 호선에는 `hull`, `name`, `planned_mh`, `actual_mh`, `planned_blocks`, `completed_blocks`, `delayed_blocks`, `erection_progress_pct`가 들어간다.

- 기준일은 KST 오늘이다. 계획 공수는 현재 등록된 조립 단계 계획 공수의 합이고, 실적은 기준일까지 작업 일지가 기록한 공수의 합이다.
- 탑재 진척률은 계획 블록 중 기준일까지의 최신 검사 결과가 합격인 블록의 비율이다. 계획이 없으면 `null`이다. 같은 시각의 검사 기록은 ID 내림차순으로 판정한다.
- 지연은 최신 예정일이 기준일보다 이르고 검사 합격으로 완료되지 않은 계획 블록이다. 기준일 당일 예정은 포함하지 않는다.
- 공수와 탑재 지표를 각각 호선 단위로 먼저 합쳐 작업 일지와 검사 이력이 서로 곱해지지 않게 했다. 집계는 한 SQL 문으로 읽는다. SQL 호출 수를 확인했고 처리 시간은 측정하지 않았다.

## 연결 상태

- `app.py`의 인증 이후 GET 분기에서 `read_db()`로 집계를 호출한다. 쓰기 동작은 등록하지 않았다. 기준일이 바뀌면 응답도 바뀌므로 기존 데이터 버전 캐시를 사용하지 않는다.
- 기존 `hull_progress`, `erection_plans`, `erection_records` 조회 권한을 모두 요구한다. 메뉴 권한 정의는 그대로다.
- 포털 홈의 서비스 카드에서 `/hull-progress/`로 진입한다. 포털은 HTML을 제공하고 기존 `/api/` 프록시로 조회를 전달한다.
- 포털 홈 헤더의 장비 모니터링 항목을 공통 내비게이션 규격에 맞춰 정리했다. 홈의 장비 모니터링 서비스 카드는 유지했다. 디자인 검사의 대상에 신규 페이지를 포함했다.

## 검증

- `tools/verify erp portal design` 실행. ERP 96건 실행, 95건 통과·1건 건너뜀. 포털 문법과 전체 디자인 검사 모두 통과했다.
- 신규 테스트는 집계 중복 방지, 최신 검사 결과, 기준일 경계, 데이터 없는 호선, 권한 부족 시 SQL 미실행을 확인했다. 블록 1개와 301개 모두 화면 집계 SQL 1회였다.
- 동일한 디자인 검사기에 새 페이지를 임시 지정한 검사와 페이지 스크립트 문법 검사를 통과했다.
- Chrome에서 임시 응답으로 표, 막대 공통 축, 좁은 화면, 로그인 필요·권한 부족·재시도 표시를 확인했다. 임시 SQLite ERP와 포털 HTTP 서버에서 홈 카드, 페이지 응답, 비로그인 401, 포털 로그인 후 API 200을 확인했다. ERP HTTP 테스트에서 일부 조회 권한 계정의 403 및 POST 거절도 확인했다. 운영 PostgreSQL 실측은 남아 있다.

## 3D 화면 개편 (2026-12-02, `446e001`)

- 화면: 야드 사진 HUD 지표 → 호선 카드 레일 → Three.js 3D 무대(`apps/portal/hull-progress-scene.js`, 포털 `/hull-progress/scene.js`) → 공정 단계별 공수 · 호선 비교 표. Three.js는 장비 모니터링과 같은 CDN importmap(0.160.0)을 쓴다. 형상이 없거나 WebGL·CDN을 못 쓰면 블록 타일 목록으로 대신한다.
- API: `GET /api/hull_progress_dashboard?hull=<호선>` → `{as_of, hull, name, geometry, blocks[]}`. 블록마다 `status`(done·late·building·planned·unplanned), 계획·검사, 공정 단계 공수, 권한이 있으면 `box`(`block_geometry`)와 구역·조립·중량(`block_details`). SQL 3번 고정(테스트로 확인).
- 날짜 슬라이더의 블록 상태는 화면에서 계산한다: 그날까지 합격한 블록은 완료, 오늘 이전 예정일을 넘긴 미완료는 지연, 미래 날짜에서 예정일이 지난 블록은 계획상 탑재.
- 검증: ERP 119건, 디자인 검사, 실제 데이터 사본(원격 DB 읽기 전용 복사)과 임시 관리자 계정으로 헤드리스 Chrome 1440px·390px·다크, 재생·블록 선택·시점 전환·형상 없는 호선(SN2037) 확인. 실제 계정 로그인과 실기기(iPhone Safari)의 WebGL 성능은 확인하지 않았다.
- 남은 항목: 블록 상자는 ERP 추정 형상이라 선형이 상자 모양이다. `model_asset`(OBJ)을 쓰면 실제 블록 모양을 그릴 수 있지만, OBJ는 `apps/twin/data/models`에 SN2040·SN2046 두 호선만 있고 SN2040 하나가 19MB라 이번에는 넣지 않았다.

## 트윈 블록 모델 사용 (2026-12-02, `c7a4eff`)

- 3D 화면이 상자 대신 트윈의 블록 OBJ(`apps/twin/unity/Assets/ShipyardTwin/Runtime/Resources/ShipyardTwin/Models/<호선>/<블록>.obj.bytes`, 12개 호선 948개)를 쓴다. 탑재 완료는 트윈 도장색 그대로, 나머지는 같은 색 반투명(.16). 날짜 재생·타임라인은 요청에 따라 뺐다.
- 포털 `apps/portal/hull_models.py`: `GET /hull-progress/models/<호선>` → `{블록: OBJ 텍스트}` gzip JSON, 로그인 없음(트윈 WebGL 빌드에도 들어 있는 예시 자산), 이름은 `[A-Za-z0-9_-]{1,40}`만 받고 호선 폴더 밖은 읽지 않는다. 파일 시각·크기가 바뀌면 다시 묶는다. `SIWS_TWIN_MODELS`로 폴더를 바꿀 수 있다.
- ERP 블록 응답에 `cog`(무게중심)를 더했다. OBJ 꼭짓점의 원점이 무게중심이다. ERP 값과 OBJ 머리말 948개가 모두 일치했다.
- 모델 파싱은 화면 스레드에서 12ms마다 양보하며 진행한다. 헤드리스 Chrome(SwiftShader)에서 호선당 약 1~1.7초.
- 남은 항목: 실기기(iPhone Safari)에서 SN2040(약 1.6MB 전송, 블록 138개) 성능은 확인하지 않았다. 트윈 파이프라인이 모델을 다시 만들면 포털은 자동으로 새 파일을 쓴다.
