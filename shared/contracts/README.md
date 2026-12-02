# ERP–Twin 연동 기준

- ERP PostgreSQL과 ERP API를 업무 계획의 원본으로 사용한다. Portal과 Twin은 각자 DB를 연결하지 않는다.
- 기존 ERP OpenAPI 문서는 ERP의 `/docs`와 `/api/openapi.json`에 있다.
- 호선·블록·시설 ID와 좌표계는 ERP 조회와 Unity 파싱에서 함께 검토한다. [Twin 데이터 형식](../../apps/twin/docs/TWIN_FORMAT.md)을 참고한다.
- 응답을 변경할 때 ERP 조회와 Twin 소비 코드를 같은 PR에서 검증한다.

## 야드 계획 재생에 쓰는 데이터

- ERP의 `GET /api/hull_overview`는 호선별 `lifecycle_status`, `erection_planned_count`, `erection_accepted_count`, 진수·시운전·인도 예정일과 실적일, 마지막 확인된 이동일·도착지를 반환한다. 탑재 합격 수는 계획에 있는 고유 블록의 최신 검사 판정으로 계산한다. 예정일 경과는 실적 미등록으로 표시하며 인도 완료는 인도 실적일에 근거한다. 생산 관제와 Twin이 이 조회를 공유한다.
- 선석 예약과 모의 재생은 계획 데이터다. 확인된 이동은 `quay_shifts.actual_day`로 기록한다. 안벽 의장·시운전 준비의 설치는 진수와 해당 안벽 접안 실적을 확인하며, 귀항 후 보완·인도 준비에는 시운전 귀항 실적도 필요하다.
- 귀항 후 보완·인도 준비의 계획 기간은 귀항일부터 인도 전날까지다. 담당 선석 배정을 같은 기간으로 확인하고, 인도 실적 등록 전에 해당 패키지의 발행과 합격 수량을 확인한다. 의장품을 `outfit_item_links`로 작업 패키지에 연결하면 해당 작업지시의 설치·검사 기록이 의장품 실적의 근거가 된다.

| 기능 | ERP 원본 | 현재 Twin 동작과 추가로 필요한 정보 |
|---|---|---|
| 안벽·선석 배정 | `berths`, `berth_assignments`, `shift_points`, `hull_placements` | Twin 야드 전경은 기준일에 유효한 선석 배정과 등록된 접안 좌표로 탑재된 블록을 배치한다. 도크에서는 `hull_placements`를 사용한다. 수심과 설계 흘수 비교는 사전 검토용이며 실제 이동 조건에는 작업 시점의 흘수와 여유 수심이 필요하다. |
| 크레인 작업 | `crane_assignments`, `equipment_specs`, `erection_timeline` | Twin은 탑재일 기준 단일 크레인 재생을 제공한다. ERP 배정을 재생하려면 장비별 모델 ID와 가동 범위, 인양·착지 위치를 연결해야 한다. 용량과 작업시간만으로 도달 가능 여부나 장비 간 간섭을 판단할 수 없다. |
| 호선 이동 | `quay_shifts`, `shift_points`, `dock_bookings`, `berth_assignments` | ERP에는 출발·도착 지점과 예정·실적일이 있다. Twin에서 이동을 재현하려면 시간 또는 이동 시간, 야드 좌표의 항로와 각 지점에서의 자세가 필요하다. 해상 상태 ID는 좌표나 항로로 해석하지 않는다. |
| 블록 이동 | `block_stock_plans`(계획 적치), `moves`·`telemetry`(이동 실적 및 관측) | Twin은 날짜별 적치 위치를 읽으며, 연속 적치 사이를 추정 보간할 수 있다. 실제 운반 계획 재생에는 장비, 출발·도착 시각, 경로 및 소요시간이 필요하다. 실적과 계획을 구분해 표시하고, 인양일에 유효한 적치 기록이 없으면 출발 적치 위치를 미상으로 처리한다. |

업무일 기반 계획을 시각 단위로 연동할 때는 ERP의 업무 시간대를 명시한다. 안전성 검증이나 실제 작업 지시에는 별도로 검증된 장비 제원, 경로 및 현장 조건을 사용한다.

### 작업지시 생산 실적

- `GET /api/production_results`는 기존 실적 필드와 함께 `lot_no`, `work_order`, `parent_order`, `hull`, `block`, `activity`, `stage`, `cadence`, `plan_id`, `mbom`을 제공한다. `id`는 개별 실적·검사 기록의 키, `lot_no`는 같은 작업지시의 재검사를 묶는 관리용 키다. 권한이 있는 ERP 세션으로 조회하며 `?hull=<호선 ID>`를 주면 페이지 객체를 받는다.
- `actual`은 현장 업무일이다. `actual_start_at`과 `actual_end_at`은 기록된 한국시간(ISO 8601, `+09:00`)이다. `work_area`와 `equipment`는 작업자가 등록한 실제 시설·장비 ID다. `planned_work_area`는 워크센터 기준 계획 시설이다. 기존 데이터의 미기록 값과 호선 단위 활동의 미지정 블록은 `null`로 반환한다.
- `issued_lots`에는 실적일까지 작업지시(일일이면 상위 주간 지시)에 배정된 자재 출고 문서, 입고 로트, Heat No, 밀시트 번호와 로트별 출고량이 들어간다. 조회 시점의 출고 연결을 참조하며 실제 자재 사용량의 스냅샷으로 해석하지 않는다.
- 트윈에서 일반 작업 실적을 표시할 때는 위 ID로 조인한다. 실제 블록 위치 변경과 탑재 완료의 근거는 확정된 `moves`와 합격 `erection_records`를 유지한다. 일반 작업 실적은 기존 탑재 재생 일정과 별도의 조회 데이터다.

### 이동 지점 좌표와 일정 조회

- ERP **안벽 계획 → 대일정 → 이동 지점 좌표**에서 도크·선석·해상 지점의 기준 자세를 등록한다. XYZ는 ERP 야드 좌표계의 m 단위이며, 점은 선미 중앙의 선체 기선 기준이다. 선수 방향은 야드 +X에서 +Y 쪽으로 0 이상 360도 미만이다. 선석의 `start_m`은 안벽을 따라 잰 거리로 유지하며, 좌표를 자동 추정하는 데 사용하지 않는다.
- `GET /api/shift_points`의 `position_known`과 `position`으로 등록 여부와 좌표를 구분한다. 좌표가 미등록된 기존 지점은 `position_known: false`와 `position: null`을 반환한다. 등록한 자세는 정박 지점 기준이며 개별 호선의 흘수 보정이나 항로는 별도 데이터다.
- Twin의 **블록 탑재 → 호선 선택 → ERP 야드 일정**에서 해당 호선의 선석 배정, 크레인 배정, 호선 이동 예정·실적, 블록 적치 계획과 이동 이력을 읽는다. 각 조회는 ERP 권한을 따른다. 조회 불가 및 미등록 좌표를 화면에 표시한다.
- 웹 Twin은 열거나 새로고침할 때 ERP를 다시 조회한다. 야드 전경의 기본 기준일은 오늘이며 `/twin/?asof=YYYY-MM-DD`로 다른 날짜를 확인할 수 있다. 선석 위치는 배정 기간에 표시하며, 가장 최근 이동의 목적지가 해상일 때는 선석에서 숨긴다. 이동일은 실제일이 있으면 실제일을, 없으면 예정일을 사용한다. 블록 탑재 재생은 도크 작업 구간을 재생한다.

### 시설 방향과 도크 점유

- `location_geometry.heading_deg`는 시설 크기 `size_x_m`이 놓이는 방향이다. 도크는 이 방향이 바다 쪽(도크 게이트)을 가리킨다. 같은 방향의 도크가 600 m 안에 모이면 Twin과 Portal 지도는 그 도크들의 게이트 선을 해안선으로 하는 구역 하나로 포장면과 호안을 만든다. 본 야드의 도크는 0°, 남측 생산단지(FLEET·DEMO-A·DEMO-B 라인)의 도크와 피어는 해안을 따라 292°다. 라인 배치는 `apps/erp/arrange_yard_lines.py`가 정한다.
- 크기, 중심, 방향, 종류가 같은 시설(예: `DTW-DOCK`과 `GY-DOCK2`)은 같은 건물의 별칭으로 보고 하나만 그린다. 이름에 "트윈"이 없는 시설, 그다음 ID가 앞선 시설을 남긴다.
- 한 도크에 여러 호선이 배치되어도 모든 호선을 선택하고 재생할 수 있다. 탑재된 블록은 해당 호선의 `dock_bookings` 기간(종료일 포함)에만 도크에 그린다. 예약이 없는 호선은 항상 그린다. 재생 중인 호선과 같은 도크에서 선체 길이가 겹치는 다른 호선의 탑재 블록은 숨긴다.

### 레일 주행 크레인

- `crane_rails`(ERP **형상·배치 → 크레인 레일**)는 장비별 주행 구간이다. `rail_x0/y0 → rail_x1/y1`은 레일 중심선의 양 끝(야드 m)이고, `gauge_m`은 레일 간격, `jib_heading_deg`는 지브가 작업 구역 쪽을 향하는 방향(야드 +X에서 +Y 쪽)이다. 장비 능력(`equipment_specs`)이 골리앗·갠트리·지브 크레인인 장비만 등록할 수 있다. 같은 레일을 나눠 쓰는 크레인은 서로 겹치지 않는 구간을 갖는다. 배치는 `apps/erp/seed_yard_cranes.py`가 정한다.
- 레일 위치는 0(시작점)~1(끝점)의 비율이다. 레일 지브 크레인은 ERP 크레인 배정(`crane_assignments`)이 있는 시간에만 일한다. 배정이 없으면 대기 위치에서 붐을 세우고 훅을 올린 채 아무것도 들지 않는다. `크레인 정비` 배정 동안은 `정비`로 멈춰 있다. 작은 크레인이 드는 것은 의장품(배관·케이블 드럼·소형 기기·비계·용접기 등)이고, 선체 블록은 골리앗이 든다.
  - 계산은 ERP 한 곳에서 한다(`apps/erp/yardsim.py`의 `crane_activity`·`jib_state`). `GET /api/crane_activity`(선택 `?at=ISO 시각`)는 지금 모든 레일 지브 크레인의 상태를 돌려준다. 필드는 공유 재생의 장비 항목과 같고 `assignment`, `hull`, `lift_no`/`lifts`, `load_kind`(`의장품`)가 더 있다. 권한은 `crane_rails`와 `crane_assignments` 조회다.
  - Twin은 공유 재생 중이 아니면 이 경로를 1초마다 읽어 그린다(ERP 미연결이면 대기 자세). Portal 지도의 크레인 탭도 이 경로를 읽는다. 장비 피드(InfluxDB)는 같은 ERP 모듈을 불러 1초마다 기록하며, 크레인 계획은 사용자 세션으로 1분마다 다시 읽는다.
  - 대기 위치는 주행 구간의 가운데(0.5)다. 같은 레일의 두 크레인이 떨어져 기다린다. 작업은 대기 위치에서 시작해 대기 위치로 돌아와 끝난다.
  - 작업 시간 안의 동작: 처음 6 %는 작업 위치로 레일 주행, 마지막 6 %는 대기 방향으로 선회하며 대기 위치로 복귀. 그 사이는 12분 단위 인양을 반복한다(시간 ÷ 12분, 최소 1회).
  - 인양 1회의 구간: 선회(인양 지점 쪽) 18 %, 권하 14 %, 인양(권상, 하중) 14 %, 선회(착지 지점 쪽, 하중) 20 %, 착지(권하, 하중) 14 %, 권상(해제) 12 %, 작업 대기 8 %. 첫 인양은 대기 방향에서, 이후 인양은 직전 착지 방향에서 돌아 나온다. 보간은 3x² − 2x³이고 선회는 짧은 쪽으로 돈다.
  - 인양·착지 지점은 `crane_lifts`(없으면 레일 뒤 자재 위치와 지브 방향 0.7 반경으로 추정)이고, 훅 높이는 지점 높이다. 인양물을 옮길 때는 두 지점 중 높은 쪽 + 8 m다. 붐 각도는 acos(반경 ÷ 붐 길이)를 붐 각도 범위로 제한한 값이다.
  - 장비 피드는 이 값을 `position`, `state`, `hook`(안벽 기준 m), `load`(t), `slew`(도), `luff`(도)로 저장한다.

### 남측 생산단지 골리앗

- 남측 4·5·6도크(`FLEET-DK`, `DEMO-A-DK`, `DEMO-B-DK`)는 중심 간격이 65 m라서, 도크마다 골리앗을 두면 이웃 레일이 약 4 m 간격으로 붙었다. 그래서 다음처럼 정리했다(`apps/erp/seed_yard_cranes.py` `arrange_goliaths`).
  - `FLEET-GC`: 남측의 유일한 골리앗이다. 4·5도크를 함께 덮는다. `crane_rails`에 등록된 레일 간격은 120 m이고, 바깥 벽에서 5 m에 레일이 있다. ERP 탑재 준비 검사(`resources.cranes`)는 등록 레일 사이에 중심이 있는 도크(5도크 포함)를 이 골리앗의 작업 도크로 본다.
- 6도크(`DEMO-B-DK`)와 그 PE 야드(`DEMO-B-YARD`)는 폐쇄했다(`apps/erp/consolidate_south_docks.py`). 시설·좌표·작업장 연결·이동 지점과 `DEMO-B-GC`, `JC-DEMO-B-DK-1·2`를 지웠다. 3라인의 조립장·선행의장장·창고·피어·트랜스포터(`DEMO-B-TP`, 기지 `DEMO-B-OUT`)는 남는다.
  - 6도크 호선은 21일 뒤 4·5도크의 빈 기간으로 옮겼다: SN2057 `FLEET-DK` 2026-10-12~10-30, SN2058 `DEMO-A-DK` 2026-11-23~12-11, SN2059 `FLEET-DK` 2027-01-04~01-22. 마일스톤·안벽 배정·이동·공정·ITP·NCR·펀치·의장 작업·피어 크레인 작업도 21일 옮겼다.
  - 탑재 계획·골리앗 배정·PE 적치·조립 단계·진행 실적은 새 도크 기준으로 `seed_hull_simulation`의 ERP 쓰기 규칙으로 다시 만들었다(`HOST_LINE`).
  - 5도크 바깥쪽이 비어 `seed_yard_cranes.py` 배치 규칙대로 `JC-DEMO-A-DK-1·2` 지브 크레인이 생겼다.
  - `DEMO-A-GC`: 운영을 중지했다. 장비 능력과 레일을 지웠고, 이동 실적 이력 때문에 장비 기본 정보는 이름에 '운영 중지'를 붙여 남겼다.
- `DEMO-A-GC`의 블록 탑재 배정은 원래 순서대로, 원래 날짜 이후 `FLEET-GC`의 가장 이른 빈 시간(05~23시)으로 옮겼다. 날짜가 바뀐 블록은 다음을 함께 맞췄다.
  - 탑재 계획 전망일(`erection_plans.forecast`, 기준일은 그대로)
  - 마지막 적치 종료일
  - 탑재가 진수일을 넘긴 호선의 도크 예약 종료일(SN2056 2027-01-01 → 01-02)
- `crane_rails`는 골리앗·갠트리 크레인의 레일 간격을 200 m까지 받는다(지브 크레인은 60 m).
- Twin은 레일이 등록된 골리앗을 그 레일의 중심선·폭·길이로 세운다. 그 폭 안에 들어가는 다른 도크에는 골리앗을 따로 만들지 않는다.
- 공유 재생에서 골리앗 대기 위치는 레일 앞쪽 8 %(도크 머리 PE장 위)다.
- 운반 차량 근거로 쓰는 이동 실적 장비는 장비 능력이 트랜스포터인 장비만이다.

### 레일 크레인 붐 제원과 인양 지점

- `crane_kinematics`(ERP **형상·배치 → 크레인 붐 제원**): `boom_m`(선회 지지점에서 붐 끝까지), `pivot_height_m`(안벽 면 위 지지점 높이), `luff_min_deg`·`luff_max_deg`(수평 기준 붐 각도 범위, 작업 반경 = 붐 길이 × cos(각도)), `rest_luff_deg`(대기 각도), `staging_offset_m`(레일 뒤 자재 적치 거리). 레일이 등록된 장비만 받는다.
  - `danger_margin_m`(빈 값이면 5 m)은 위험반경 여유다. 위험반경 = 최대 작업 반경(붐 길이 × cos(최소 붐 각도)) + `danger_margin_m`.
- `crane_load_charts`(ERP **형상·배치 → 크레인 정격하중표**): 붐 제원이 있는 크레인의 `radius_m`(선회 중심에서 훅까지 m)별 `capacity_t`(정격하중 t). 반경은 붐 제원의 최소~최대 반경 안, 하중은 장비 정격 이하이며 반경이 커질수록 같거나 작아야 한다. 점 사이 반경은 더 먼 점의 정격을 쓰고, 마지막 점보다 멀면 0이다(`geometry.chart_capacity`).
  - 정격하중표가 있으면 `crane_lifts`와 `crane_assignments` 저장 시 인양 중량이 그 작업 반경의 정격 이하인지 확인한다. 작업 반경은 인양·착지 지점 중점에서 가장 가까운 레일 위치부터 두 지점까지 거리 중 큰 값이다(`geometry.lift_radius`, 재생과 같은 서는 위치).
  - `GET /api/crane_activity`와 공유 재생의 지브 크레인 항목에 `danger_radius_m`, `rated_t`(현재 반경 정격, 표 없으면 null), `overload`, `load_chart`가 있다.
  - Twin은 지브 크레인을 클릭하면 위험반경·최대/최소 반경·정격하중표 반경 링과 현재 훅 반경을 지면에 그리고, 패널(`crane-panel`, `CraneSafetyView`)에 정격 대비 인양 중량을 표시한다. 골리앗은 대상이 아니다.
- `crane_lifts`(ERP **형상·배치 → 크레인 인양 지점**): 크레인 배정 하나의 `pick_x/y/z`(인양 지점)와 `drop_x/y/z`(착지 지점). x·y는 야드 m, z는 안벽 면 기준 훅 높이(m)다. `point_source`는 `현장 계획` 또는 `추정`이다. 두 지점은 레일에서 최대 작업 반경 안이어야 한다.
- `apps/erp/seed_yard_cranes.py`가 레일을 작업장·창고 건물과 떨어지게 배치한다. 문형 구조와 선회 균형추 반경 11 m에서 2 m 이상 띄운다. 건물 없는 구간이 80 m 이상이면 두 대가 나눠 쓰고, 아니면 한 대만 둔다. 배치에서 빠진 크레인(예: 남측 1라인 도크 2호기)은 작업을 같은 도크 크레인의 빈 시간으로 옮기고, 빈 시간이 없는 작업만 지운 뒤 레일·제원·장비를 지운다. 그다음 레일 크레인(현재 19대)의 제원과 정비·블록 탑재를 뺀 레일 크레인 배정의 인양 지점을 `추정`으로 채운다. 인양 지점은 레일 뒤 안벽의 자재 적치 위치, 착지 지점은 크레인 도크에 있는 호선의 갑판(주행 구간이 선체와 겹치지 않거나 닿지 않으면 도크 바닥)이다. 다시 실행하면 `추정` 지점만 다시 계산하고 `현장 계획` 지점은 그대로 둔다.
- 공유 야드 재생(`/api/yard_sim`)에서는 재생 호선의 레일 지브 크레인 배정을 위와 같은 규칙으로 움직인다.
  - 장비 항목: `crane_type`(`jib`, 골리앗은 `gantry`), `slew_deg`, `luff_deg`, `radius_m`, `tip_z`, `boom_m`, `pivot_height_m`, `load_t`, `work`(배정 작업), `kinematics`(제원 출처).
  - `source`는 인양 지점이 `현장 계획`이면 `plan_sim`, `추정`이거나 없으면 `estimated`다.
  - 지브 크레인 작업 구간의 재생 속도는 초당 30분이다(12분 인양 1회가 약 0.4초). 블록 운반·인양 구간(초당 20분)과 겹치면 느린 쪽을 쓴다.

### 공유 야드 계획 재생 (`/api/yard_sim`)

- ERP 프로세스 하나에 재생 세션 하나를 메모리에 둔다(`apps/erp/yardsim.py`). Portal 장비 모니터링 지도와 Twin(웹·데스크톱)은 같은 세션을 읽는다. 각 화면은 따로 이동을 계산하지 않는다. 두 응답 사이의 위치를 보간해 부드럽게 보여 주기만 하고, 날짜 이동·처음부터·반복 경계에서는 보간 없이 바로 바꾼다. 재생은 ERP 계획·실적·재고·블록 확정 위치를 수정하지 않는다.
- 권한: `hull_placements`, `location_geo`, `erection_timeline`, `block_stock_plans`, `crane_assignments`를 조회할 수 있는 사용자.
- `GET /api/yard_sim` → `{scenario, clock, blocks[], equipment[], activity[], sources}`. 세션이 없으면 `{"scenario": null}`을 반환한다.
- `POST /api/yard_sim` 동작:
  - `open`: `hull`, 선택 `start`·`end`(날짜), `days_per_second`, `reset`. 같은 시나리오를 다시 열면 시계를 유지한다.
  - `play`, `pause`, `speed`(`value`: 0.05~32의 배수), `seek`(`value`: ISO 시각), `restart`, `close`.
- `scenario`: `id`(`호선:시작일:종료일`), `hull`, `dock`, `start`·`end`(한국시간), `unplaced`(적치 계획 없는 블록, 크레인 없는 인양, 운반 장비를 연결하지 못한 블록), `actual`(이동 실적·계측 건수).
- `clock`: `time`(한국시간 ISO), `plan_day`, `playing`, `speed`, `cycle`(반복 회차), `version`(날짜 이동·처음부터·반복마다 증가), `work`(운반·인양 구간 여부).
  - 기본은 Twin `DaysPerSecond`(초당 4일)로 흐른다.
  - 블록 운반·인양 구간에서는 초당 20분으로 느려진다. 둘 다 속도 배수를 곱한다.
  - 구간 끝에 이르면 시작 시각으로 돌아가고 `cycle`이 1 늘어난다.
- `blocks[]`: `id`, `state`, `location`, `x`·`y`, `z`, `heading_deg`, `length_m`·`breadth_m`, `vehicle`, `crane`, `source`, `basis`.
  - `state`: 생산 중·미배치·적치·운반 대기·적재·운반 중·하역·인양 대기·인양·착지·탑재 완료.
  - `x`·`y`는 야드 m의 무게중심이다. `z`는 Unity 높이 기준의 무게중심 높이이며, 안벽 면이 12 m다.
  - 위치가 없으면 `null`이다.
- `equipment[]`: `id`(ERP 장비 ID), `kind`(crane·vehicle), `state`, `x`·`y`, `heading_deg`, `block`, `source`, `basis`, `job_basis`.
  - 크레인에는 `rail`(양 끝점, `gauge_m`, `source`), `rail_pos`(0~1), `trolley_m`, `hook{x,y,z}`가 더 있다.
  - 차량에는 `loaded`와 `route`(출발·도착 시설)가 더 있다.
- `source`:
  - `plan`: ERP 계획 위치. 적치 슬롯, `hull_placements` + 블록 형상으로 구한 착지 위치, 대기 위치.
  - `plan_sim`: ERP 시각을 따른 모의. 크레인 배정의 시작 시각·시간 안에서 주행 20 %, 인양 15 %, 인양 주행 35 %, 착지 15 %, 해제 15 %로 나눈다.
  - `estimated`: ERP에 시각·경로가 없어 추정한 값. 아래를 참고한다.
  - 재생은 `actual`을 만들지 않는다. 확정된 `moves`는 블록을 운반한 장비를 고르는 근거로만 쓴다.
- 추정값:
  - 운반: 다음 적치가 시작하는 날 08:00부터(같은 날 인양이 있으면 05:00부터) 장비별로 차례대로 한다. 출발지까지 빈 차로 2 m/s, 적재 10분, 직선 경로로 1 m/s, 하역 10분이다.
  - 운반 장비 선택 순서는 다음과 같다. 근거가 없으면 장비 없이 위치만 바꾸고 `transports_without_vehicle`에 표시한다.
    1. 같은 블록·같은 출발·도착의 확정 이동 실적 장비
    2. 출발·도착 시설에 배치된 트랜스포터
    3. 같은 구역에 배치된 트랜스포터
  - 레일 미등록 크레인: 도크 축을 따라 도크 머리 100 m 안쪽부터 게이트 10 m 앞까지를 레일로 본다(Twin 골리앗과 같은 규칙). 레일 간격은 도크 폭 + 16 m다.
  - 크레인 배정이 없는 탑재: 탑재일 08:00부터 2시간으로 보고, 도크에 배치된 크레인을 쓴다.
  - 크레인이 닿지 않는 적치 위치: 인양 전에 레일 시작점 근처의 인양 위치까지 지상 운반을 추가한다.
- 적치 계획이 없는 블록은 탑재일까지 미배치로 두고 그리지 않는다. 그 뒤에는 착지 위치에 탑재 완료로 둔다.

### 장비 모의 계측 이력

- 포털의 `GET /equipment/history/{asset_id}`는 ERP 세션 인증이 필요하며, 장비 한 대의 최근 10분 표본을 시간 오름차순으로 반환한다. 기존 유형별 `/equipment/observations/{kind}`는 최근 로그 용도다.
- 표본에는 `asset_id`, `observed_at`(UTC), `source`, `position`(등록 경로 진행률 0~1), `state`, `speed`(km/h), `load`(t), `hook`(m 또는 null)이 포함된다. 현재 이력은 `simulation` 출처다.
- ERP 배정은 장비 ID와 한국시간 작업 창으로 조회하며 예정 작업으로 표시한다. 관측 표본은 작업 수행 및 블록 이동 확정의 근거로 사용하지 않는다. 고정 데모 장비 ID와 ERP 장비 ID의 대응은 포털 선택 장비에서 확인한다.
- 표본 위치를 트윈에서 재현할 때는 동일 장비 ID·시각의 진행률과 동일한 레일 또는 경로를 사용한다. Unity의 기존 레일 모의 움직임은 아직 이 이력 조회를 사용하지 않는다.

### 설비 이상 알림과 NCR

- 포털 감지기(`apps/portal/equipment_alerts.py`)는 위 `equipment` 측정값을 5초마다 한 번의 Flux 조회로 읽어 정격하중 초과, 비정상 선회·속도, 신호 끊김을 판정한다. 출처 태그와 관계없이 같은 규칙을 쓰고, 알림에는 판정에 쓴 표본의 `source`를 남긴다.
- 정격은 ERP에서 읽는다. 지브 크레인은 `crane_load_charts`에서 현재 작업 반경(`crane_kinematics.boom_m` × cos(`luff`))의 정격(표 사이는 더 먼 점, `geometry.chart_capacity`와 같은 규칙), 표가 없으면 `equipment_specs.capacity_t`다. 정격이 없는 장비는 하중을 판정하지 않는다. 속도 제한은 `equipment_specs.equipment_type`별 값이며, 알림의 작업 맥락은 감지 시각(KST)을 포함하는 `crane_assignments` 작업 창이다. 포털은 ERP 계정이 없으므로 이 조회는 로그인한 사용자 세션으로 5분마다 한다.
- 알림은 포털의 로컬 SQLite에 두고 ERP에 쓰지 않는다. 관측 표본과 알림은 작업 실적이나 이동 확정의 근거가 아니다. ERP에 남는 것은 사람이 초안을 확인해 등록한 NCR뿐이다.
- NCR 등록은 기존 `POST /api/ncrs`(필드 `hull`, `block`, `description`, `cause`, `disposition`, `raised_day`; `id`·`point`는 빈 값으로 보내 ERP가 번호를 매김)를 사용자 세션으로 호출한다. 검증과 권한(`ncrs` 쓰기)은 ERP가 판단한다. 초안의 호선·블록은 감지 시각의 크레인 배정에서 가져오고, 배정이 없으면 사용자가 고른다. 내용에는 측정값·기준·근거·`source`·알림 번호가 들어가며, 모의 계측이면 그 사실을 적는다.

### 의장 작업 진척

- `outfit_works`는 기존 의장 작업계획이다. `GET /api/outfit_orders?hull=<호선 ID>`의 `rows`에는 발행 작업지시 ID와 계획 ID(`work`), `hull`, `block`, `outfit_zone`, `system_code`, `outfit_trade`, `work_phase`, 시설 ID(`work_area`)가 있다. 선내·안벽의장은 블록이 없는 호선·구역 작업도 지원한다. 구역은 기존 ERP 구역 코드이며, 계통 코드는 작업지시에 등록한 식별자다.
- `planned_qty`, `installed_qty`, `accepted_qty`는 같은 `outfit_unit`으로 반환한다. `progress_pct`는 검사 합격량 기준이고 `actual_mh`는 설치 실적의 공수 합계다. 재검사 이력은 `/api/outfit_inspections`, 설치 기록은 `/api/outfit_installations`에서 읽는다. 같은 설치 실적의 재검사는 수량을 중복 집계하지 않는다.
- 트윈에서는 `hull + block`으로 기존 블록에 의장 상태를 연결하고, 블록이 없는 작업은 호선·구역 상세에서 표시할 수 있다. 현재 API는 조회 권한을 따르며 구역의 3D 좌표와 개별 설비 모델 위치는 제공하지 않는다. Unity의 의장 상태 렌더링은 후속 범위다.

#### 의장 작업의 조립·탑재·자재 조건

- `outfit_conditions.id`는 의장 작업계획 ID다. `block_stage`가 연결되면 해당 작업일에 같은 블록의 지정 조립 단계가 완료되어야 설치 실적을 등록할 수 있다. `erection_required=필수`는 블록에 연결된 선행 의장에만 지정할 수 있고, 의장 검사 합격량이 계획량에 도달할 때까지 블록의 탑재 준비 사유에 표시된다.
- `GET /api/outfit_materials`는 작업에 배정한 기존 `requirements` ID와 품목·단위·필요량, 합격 입고량·출고량·남은 수량, 구매요청·발주·입고·출고 문서를 제공한다. 구매 요청량과 실제 입고·출고량은 구분한다. 하나의 소요 전량을 하나의 의장 작업에 연결하며, 해당 작업일 기준 출고가 필요량에 못 미치면 설치 실적을 막는다.
- 기존 작업의 조건과 자재 연결은 확인된 문서를 사용해 등록한다. 조건이 미등록인 기존 작업에는 신규 연동 조건이 추가되지 않는다. 기존 ERP의 독립 탑재·재고 검증은 계속 적용된다.

### 야드 공통 공간 데이터와 길찾기

- 모델·API·탐색 규칙의 원문은 [공간 데이터와 길찾기](../../docs/spatial-routing.md)다. ERP PostgreSQL의 `road_nodes`·`road_links`·`road_access`가 도로망 원본이고, Portal과 Twin은 각자 DB에 연결하지 않고 같은 ERP API를 읽는다.
- 좌표는 ERP 야드 좌표(m, `location_geometry`와 같음)다. 시각은 한국시간 `HH:MM`, 거리는 m, 시간은 분이다. Unity 위치는 `(x, 12, y)`다.
- `GET /api/spatial_network`는 노드, 구간(`path`와 평탄화한 `path_xy`, 길이, 통행 제한 `access`, 일방통행 `direction`, `speed_kmh`), 출입 연결, 검색용 장소(시설·정류장, `routable`)를 반환한다. `GET /api/route?from=&to=&mode=&at=`는 도보·도보+셔틀·차량 경로를 반환한다. 둘 다 로그인한 사용자면 메뉴 권한과 관계없이 조회할 수 있다(`menus.SIGNED_IN`). 편집은 **관리 › 도로망·공간** 메뉴 권한을 따른다.
- 길찾기 엔진은 `apps/erp/routing.py` 한 곳이다. Portal 지도와 Twin은 응답의 `path_xy`를 그대로 그린다. 직선 추정 셔틀 구간과 차량 통행이 막힌 구간을 지나는 셔틀 구간은 승차 경로로 쓰지 않는다.

### 야드 셔틀 노선

- ERP 원본은 다음 네 테이블이다. 모듈은 `apps/erp/shuttle.py`, 시연 데이터는 `apps/erp/seed_yard_shuttle.py`, ERP 메뉴는 **관리 › 야드 셔틀**이다.
  - `shuttle_stops`: 정류장. 야드 m 좌표와 선택적 시설 `location`
  - `shuttle_routes`: 노선. 첫차·막차 `HH:MM` 한국시간, 배차간격(분)
  - `shuttle_route_stops`: 노선별 정류장 순서 `stop_seq`와 이전 정류장에서 오는 구간
  - `shuttle_vehicles`: 셔틀 차량. 배정 노선·차종·좌석·운행 상태
- `GET /api/shuttle_network`는 위 데이터를 한 문서로 반환한다. 로그인한 사용자는 메뉴 권한과 관계없이 조회한다.
  - 각 노선의 `legs[]`는 `from`, `to`, `run_min`, `length_m`, `path`(출발·도착 정류장을 포함한 `[x, y]` 목록, 야드 m), `path_xy`(같은 점의 평탄화), `path_source`를 가진다.
  - 노선은 정방향 순서로 저장된다. 역방향은 `stops`와 각 `path`를 뒤집어 사용한다.
- 구간 경로는 `apps/erp/seed_spatial.py`가 ERP 도로망의 차량 최단 경로로 계산해 넣었다. 현재 모든 구간이 `path_source=야드 도로`다.
  - `직선 추정`은 도로로 이어지지 않는 구간 표시로만 남기며, 길찾기의 승차 경로로 쓰지 않는다.
  - 도로 위로 옮긴 정류장: `SOUTH-DOCK`(PE 야드 안 → 도크 헤드 도로), `SOUTH-PIER`(안벽 뿌리부 → 의장 안벽 전면 도로), `SOUTH-GATE`(진입로 위).
- 운행은 차량별 운행 계획(`shuttle_vehicle_plans`)에서 만든 편(trip)을 따른다. 계획이 없는 노선은 공시 시간표를 쓴다.
  - 정류장 정차 시간 `shuttle_route_stops.dwell_sec`을 비우면 30초, 회차 시간을 비우면 3분으로 가정한다.
  - `GET /api/shuttle_schedule`은 그날의 편, 노선별 공시·실제 간격, 가정 목록을 반환한다.
  - `GET /api/shuttle_positions?at=`은 차량 상태를 반환한다.
  - 계산은 `apps/erp/shuttle_sim.py` 한 곳에서 한다. Portal(`apps/portal/nav/fleet.js`)과 Twin(`ShuttleSimulation.cs`)의 포트는 `fixtures/shuttle_sim_vectors.json`으로 검증한다. 운행 로직을 바꾸면 `apps/erp/shuttle_sim_vectors.py`로 파일을 다시 만들고 세 테스트를 함께 돌린다.
- 길찾기의 셔틀 구간은 실제 편의 차량(`vehicle`)·편 ID(`trip`)·정류장 시각(`stop_times`)과 정확한 시각(`t0`·`t1`, 분)을 반환한다. 지도와 트윈은 이 값으로 탑승자를 해당 버스와 같은 위치에 그린다.
- 차량 위치는 운행 계획으로 계산한 시뮬레이션 값이다. 관측된 실제 위치가 아니므로 화면에도 그렇게 표시한다.
