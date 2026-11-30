# 야드 공간 데이터 · 길찾기 · 셔틀 운행 시뮬레이션

ERP PostgreSQL이 도로망·시설 연결·셔틀 노선·차량 운행 계획의 원본이다. Portal(2D 지도)과 Digital Twin(3D)은 같은 ERP API를 읽는다. 경로 계산과 셔틀 운행 계산은 ERP의 Python 모듈 한 곳에서 한다. 화면은 같은 시각과 같은 데이터에서 같은 상태를 보여 준다.

![포털 야드 셔틀 길찾기: 도보 → 셔틀 대기 → 탑승 → 하차 → 도착](media/portal/shuttle-navigation.gif)

## 구조

```
ERP PostgreSQL
  road_nodes · road_links · road_access        (공간)
  shuttle_stops · shuttle_routes · shuttle_route_stops · shuttle_vehicles · shuttle_vehicle_plans   (셔틀)
  location_geometry · yard_sites               (시설·좌표 기준)
      │
      ├─ spatial.py      Spatial Data       검증·저장, GET /api/spatial_network
      ├─ routing.py      Route Engine       도보·차량·도보+셔틀(환승) 최단 도착, GET /api/route
      ├─ shuttle.py      셔틀 기준정보       GET /api/shuttle_network
      └─ shuttle_sim.py  Vehicle Simulation 운행 편(trip) 생성과 차량 상태, GET /api/shuttle_schedule · /api/shuttle_positions
            │                (golden vectors: shared/contracts/fixtures/shuttle_sim_vectors.json)
            ├─ Portal  apps/portal/nav/*.js  ──  shuttle.html (2D SVG 지도)
            └─ Twin    Runtime/Routing/*.cs  ──  DashboardRouteFinder (3D)
```

| 책임 | ERP (원본·계산) | Portal (`apps/portal/nav/`) | Twin (`Runtime/Routing/`) |
| --- | --- | --- | --- |
| Spatial Data Management | `spatial.py` | `spatial.js`: 좌표 변환(야드 m ↔ 위경도 ↔ Mercator), 경로 기하, 라벨 충돌 배치 | `YardSpatialData.cs`: DTO·스냅샷·ERP 조회 |
| Route Engine | `routing.py` | API 호출만 | API 호출만 |
| Simulation Clock | — (시각은 요청 인자) | `clock.js` | `SimulationClock` (`ShuttleSimulation.cs`) |
| Vehicle Simulation | `shuttle_sim.py` | `fleet.js` (포트) | `ShuttleSimulation` (포트) |
| Movement Controller | — | `motion.js` `damp`·`dampAngle`(방향 보간), 버스 렌더링 | `YardTrafficView`: 방향 보간, 바퀴 회전, 제동·출발 기울기 |
| Camera Controller | — | `camera.js`: 전체 지도·전체 경로·추적·자유, fly-to, 패딩 | `YardTrafficView.SetCamera` + `OrbitCameraRig.Focus` |
| Navigation State | — | `navigation.js` | `NavigationState` (`ShuttleSimulation.cs`) |
| UI State · Motion | — | `shuttle.html`(상태 → 렌더), `motion.js`(지속시간·이징·reduced motion, 공통 프레임 루프) | `DashboardRouteFinder`(HUD·시뮬레이션 바·카메라 버튼) |

크레인·트랜스포터·작업자·블록 이동도 같은 틀로 확장한다. 시간축은 `SimulationClock`이고, ERP가 계획에서 편(trip)이나 작업 구간을 만들며, 상태 함수는 순수 함수이고, 클라이언트 포트는 golden vector로 검증한다.

## 좌표계와 단위

| 항목 | 기준 |
| --- | --- |
| 평면 좌표 | ERP 야드 좌표(`location_geometry`와 같음). m 단위, x·y. 방향각은 +x에서 +y 쪽으로 잰 도 |
| 위경도 | `yard_sites`의 원점 위경도와 x축 방위각(진북 기준 시계 방향)으로 만든 국소 접평면. ERP `geometry.yard_to_geo`와 Portal `Projection.geo`가 같은 식이다 |
| Portal 지도 | Web Mercator 픽셀(위성 영상 zoom). 정밀도를 위해 야드 원점을 뺀 로컬 픽셀로 그린다 |
| Unity | `(x, 12, y)`. 도로·정류장·경로·차량은 안벽 높이(12 m)에 둔다 |
| 거리·시간·속도 | m · 분(자정 기준, 한국시간) · km/h. 보행은 70 m/분(4.2 km/h) |
| 나침반 방위 | 방위 = 야드 x축 방위각 − 야드 방향각 |

## 데이터 모델

### 공간 (`spatial.py`)

| 테이블 | 열 | 설명 |
| --- | --- | --- |
| `road_nodes` | `id`, `name`, `x`, `y`, `node_kind`(교차로·끝점·경유점) | 도로망 꼭짓점 |
| `road_links` | `id`, `from_node`, `to_node`, `name`, `width_m`, `access`, `direction`, `speed_kmh`, `link_kind`, `data_source`, `path` | 도로 구간. `path`는 곡선 경유점 `"x,y;x,y"` |
| `road_access` | `id`, `target_type`(시설·정류장), `target`, `node`, `x`, `y` | 출입구·승차 지점과 연결 노드(120 m 이하) |

- **통행 제한** `access`: 전체·보행 전용·차량 전용·통행 금지.
- **일방통행** `direction`: 양방향·정방향·역방향. 차량에만 적용한다.
- **출처** `data_source`: 트윈 도로·배치 기준 보완·현장 확인.
- 새 제약(차종, 시간대)은 열을 더하고 `routing.allowed()`에서 판정한다.
- ERP **관리 › 도로망·공간**에서 편집하고, `road_*_remove`로 삭제한다.

### 셔틀 운행 (`shuttle.py`, `shuttle_sim.py`)

| 테이블·열 | 설명 | 비우면 |
| --- | --- | --- |
| `shuttle_route_stops.dwell_sec` | 이 정류장의 정차 시간(초), 중간 정류장에 적용 | **30초 가정** |
| `shuttle_vehicle_plans` | 차량별 운행 계획: `route`, `start_stop`(노선 종점), `first_departure`, `last_departure`, `layover_min`(회차), `data_basis`(확정·가정) | 회차 **3분 가정** |

- **운행 편 생성**: 계획이 있는 운행 차량(`service_status=운행`)은 다음과 같이 편을 만든다.
  - 첫 출발 시각에 시작 종점에서 떠나 정류장마다 정차한다.
  - 반대 종점에서 회차한 뒤 돌아온다.
  - 마지막 출발 시각까지 이를 반복한다.
- **제외 차량**: 정비·대기 차량은 운행하지 않는다.
- **시간표 대체**: 계획이 없는 노선은 공시 시간표(첫차·막차·배차간격, 차량 없음)로 편을 만든다.
- **결정성**: 같은 데이터와 같은 시각이면 같은 상태다.
- **차량 상태**: 운행 전, 출발, 운행 중, 정류장 접근, 정차, 회차 대기, 운행 종료, 정비, 대기, 미배정.
  - 구간 안에서는 사다리꼴 속도(앞 15 % 가속, 뒤 15 % 감속)로 움직인다.
  - 정류장 접근은 구간 85 % 이후다.
- **가정 표시**: 시연 계획(`seed_yard_shuttle.plans`)은 `data_basis=가정`이다.
  - 노선별 운행 차량을 왕복 시간 ÷ 차량 수 간격으로 같은 종점에서 출발시킨다.
  - 이 때문에 실제 간격(A 21분, B 28.5분)이 공시 배차간격(10분, 15분)보다 길다. 화면은 두 값을 함께 표시한다.
  - 정차 시간을 비운 정류장도 가정이다.
  - `GET /api/shuttle_schedule`의 `assumptions`와 화면 경고 표시로 이를 알린다.

## API

모두 Bearer 토큰이 필요하다. 로그인한 사용자는 메뉴 권한과 관계없이 조회할 수 있다(`menus.SIGNED_IN`). 편집은 각 메뉴 권한을 따른다.

| 경로 | 내용 |
| --- | --- |
| `GET /api/spatial_network` | 좌표 기준(`coordinates.site`), 노드, 구간(`path`·평탄화 `path_xy`·`length_m`·통행 규칙), 출입 연결, 검색용 장소(`place:`·`stop:` ref, `routable`) |
| `GET /api/shuttle_network` | 정류장, 노선(구간 `path`·`path_xy`·`run_min`·`dwell_sec`·`path_source`), 차량, 운행 계획(`plans`). 기존 계약 유지, 필드만 추가 |
| `GET /api/shuttle_schedule` | 그날의 편 `trips[{id, route, back, vehicle, basis, stops[{stop, arr, dep}]}]`, 노선별 요약(운행 차량, 공시·실제 간격), 가정 목록 |
| `GET /api/shuttle_positions?at=HH:MM[:SS]` | 모든 차량의 상태(위치·방향·속도·다음 정류장·도착 예정). 점검·폴링용 |
| `GET /api/route?from=&to=&mode=&at=` | 경로 옵션(아래 표 참고) |

`GET /api/route`의 입력과 출력:

- **위치 ref**: `place:` · `stop:` · `node:` · `xy:x,y`. 지도 지점은 150 m 안의 다닐 수 있는 도로에 붙인다.
- **mode**: all · walk · shuttle · vehicle.
- **옵션 필드**:
  - 시간: `t0`·`t1`(분), `walk_min`·`wait_min`·`ride_min`
  - 거리·환승: `distance_m`·`walk_m`·`transfers`
  - 구간: `legs`
- **구간 필드**:
  - 공통: `kind`, `t0`·`t1`, `path`·`path_xy`
  - `ride`: `route`·`vehicle{id,name}`·`trip`·`stop_times[{stop,name,arr,dep}]`·`board`·`alight`·`headsign`·`basis`

### 탐색 규칙

- 도로 구간과 출입 연결만 지나간다. 등록되지 않은 직선 이동은 만들지 않는다.
- 셔틀은 실제 편(trip)에만 탄다.
  - 도착 시각은 그 편의 정류장 시각이다(정차 시간 포함).
  - `직선 추정` 구간, 그리고 차량이 다닐 수 없는 도로(통행 금지·보행 전용·역방향 일방통행)를 지나는 구간은 타지 않는다.
- 도보+셔틀은 출발 시각부터 시간에 따라 달라지는 최단 도착을 찾는다(환승 최대 3회). 도착이 같으면 승차가 적은 쪽을 고른다.
- 도보와 도보+셔틀 중 빠른 쪽에 `fastest`를 표시한다. 차량은 비교하지 않는다.

## 화면

### Portal `/shuttle/` (2D)

| 기능 | 동작 |
| --- | --- |
| 지도 | 위성 영상과 ERP 시설 외곽(별칭 중복 제거), 도로망, 노선, 정류장, 운행 차량을 그린다. 끌어서 이동하고 휠·핀치로 확대한다. 정적 지도는 별도 레이어로 합성하고 이동 중에는 다시 그리지 않는다 |
| 라벨 | 확대 수준에 따라 표시한다(도크·안벽 → 작업장·창고 → 전부). 정류장은 항상 표시한다. 선택·경로 주변·이동 객체 주변을 먼저 놓는다. 겹침 검사 대상은 라벨, 마커, 버스와 HUD·카드 같은 오버레이다. 이름이 겹치는 시설은 ID를 붙인다 |
| 선택 | 시설·정류장·버스·지도 지점을 누르면 카메라가 이동하고 상황 카드가 열린다. 카드 내용은 시설(크기·가까운 정류장·도로 연결), 정류장(실제 편 도착 예정·차량), 버스(상태·다음 정류장·속도·운행 계획·추적·3D 상세)다. 새 선택이 이전 선택을 대체한다. 카메라가 이동하는 중에 선택해도 마지막 선택이 남는다 |
| 길찾기 | 검색(↑↓ Enter), '지도' 뒤 클릭(시설·정류장·지점), 바꾸기·지우기·초기화를 지원한다. 선택 위치의 건물·가까운 정류장을 보여 주고, 출발·도착 핀(등장·맥동)과 연결 점선을 그린다. 경로 카드에는 총 시간·도착, 시간 구성 막대, 거리·도보·대기·탑승·환승, 승하차 정류장·셔틀 도착 시각을 표시한다. 단계 목록이 있고, 지도에서는 경로가 그려지며 나타나고(Path Reveal) 흐름 화살표가 움직인다 |
| 안내(시뮬레이션) | 시계를 출발 시각으로 맞추고 진행한다. 지나온 길은 회색이고 현재 단계는 강조한다. 이동 객체는 보행자 아이콘(걸음 흔들림, 방향 화살표) 또는 탑승 버스 강조로 나타난다 |
| HUD | 단계별로 전환한다(전환 시 짧게 미끄러지며 나타남). 출발 전, 도보(현재 위치 건물·방향·남은 거리·도착), 대기(탑승 정류장·노선·차량 위치·도착 예정·대기), 탑승(차량 위치·다음 정류장·하차·남은 탑승), 하차, 도착(체크·거리·소요·환승) |
| 시뮬레이션 바 | 재생·일시정지, 시각, 탐색 막대, 배속(×1~×120), 초기화(안내 출발 또는 첫차 전), 실시간. Space는 재생 토글, Escape는 선택 해제나 지도 선택 취소다 |
| 카메라 | 전체 지도, 전체 경로, 추적(이동 객체·선택 버스), 자유(직접 조작 시 자동 전환). 열린 오버레이를 피해 대상을 놓는다 |
| 반응형·접근성 | 태블릿·폰에서 지도가 위로 가고 패널은 아래에 놓인다(안내 중 접힘). `prefers-reduced-motion`이면 전환과 맥동 없이 상태만 바뀐다. 버튼은 키보드로 조작할 수 있다 |
| 차량 3D 상세 | `?bus=<ID>`. 3D 뷰어 하나(WebGL 컨텍스트 재사용), 운행 계획·현재 상태, 지도에서 추적 |

![셔틀 운행 시뮬레이션: 여러 차량이 운행 계획대로 동시에 이동](media/portal/shuttle-fleet-simulation.gif)

### Twin (3D)

| 기능 | 동작 |
| --- | --- |
| 진입·종료 | 왼쪽 아이콘 바 › 길찾기. 이전 카메라 자세를 저장하고, 도로·정류장 범위가 패널(디자인 명세의 드로어 자리, 레일 오른쪽)을 뺀 빈 화면에 들어오도록 북쪽을 본 지도 시점(기울기 62°)으로 부드럽게 이동한다. 닫으면 저장한 자세로 돌아간다. 확대·이동·회전은 그대로 쓴다 |
| 위치 선택 | 지도 클릭 1번째는 출발지, 2번째는 도착지이며 곧바로 경로를 찾는다. 안내 문구는 '출발지를 선택해 주세요' → '도착지를 선택해 주세요' 순으로 바뀐다. 정류장 쉼터와 도로가 연결된 시설은 그 장소로 잡는다. 그 밖의 지점은 걸을 수 있는 가장 가까운 도로 지점으로 옮기고, 4 m를 넘게 옮기면 거리를 알린다(400 m 초과는 거부). 끌기와 클릭을 구분한다(8 px). 패널·카드·마커 위 클릭은 지도로 가지 않고, 선택 클릭에는 객체 상세 팝업이 열리지 않는다 |
| 변경 | 끝점별 '변경'(다음 클릭으로 그 끝점만 다시 선택), '×'(지우기), '⇅ 바꾸기', '↺ 초기화', 이름 검색 |
| 마커 | 화면 공간 UI(`MapMarkerLayer`). 출발은 파랑 핀(등장 + 맥동), 도착은 코랄 핀(바운스). 크기는 확대와 관계없이 일정하고, 카메라 뒤나 화면 밖이면 숨긴다. 정류장은 기둥 위 둥근 파란 표지판에 흰 버스 그림을 넣은 정류장 표지 모양이고(경로 정류장은 노란 테두리), 이름과 노선 배지를 확대 수준에 따라 보이고, 경로 정류장은 강조한다. 버스 마커는 노선 색, 진행 방향 화살표, '셔틀 n호 · 노선', 상태 점(운행·정차·기타)을 보이며, 경로와 무관한 버스는 흐리게 한다. 안내 중에는 현재 위치 점을 보인다. 라벨은 핀·다른 라벨과 겹치면 숨긴다 |
| 경로 | 어두운 외곽선 위에 셔틀은 노선 색, 도보는 파랑 + 흰 점선. 이동 아이콘 하나가 경로를 따라 출발 → 도착 → 출발로 왕복한다(도보 구간은 걷는 사람 원, 셔틀 구간은 노선 색 버스 원). 승차·하차·환승 지점에는 태그('4·5도크 승차 · B', '환승 A → B')를 붙인다. 패널 단계 목록도 같은 아이콘을 쓴다 |
| 이동 방식·표시 | '도보' / '도보 + 셔틀'. 탈 셔틀이 없으면 도보로 대체하고 알린다. 정류장·셔틀 표시 토글은 마커와 3D 객체를 함께 숨긴다 |
| 카드 | 상세 패널 자리(오른쪽 위)에 띄우며, 객체 상세 팝업과 동시에 열리지 않는다. 정류장 카드: 정차 노선, 운행 방향, 배차 간격(공시와 운행 계획), 다음 도착(시뮬레이션 표시), 운행 상태, 가정 데이터 표시. 버스 카드: 노선, 상태, 다음 정류장, 속도, 시뮬레이션 위치 표시, 'Portal 3D 상세'(`/shuttle/?bus=`), 추적 |
| 출발 시각 | 지금(야드 현지 시각). 길찾기 시뮬레이션(안내 시작·HUD·시계·카메라 모드)은 사용자 요청으로 뺐다. 셔틀 버스 운행 표시는 그대로다 |

- 공유 파일 추가 API(추가식):
  - `OrbitCameraRig.SetGoals(pivot, yaw, pitch, distance)`
  - `DashboardShellView.AddSidePanel`·`RemoveSidePanel`: 화면 여유 영역에서 패널을 뺀다
- 점검용 명령행: `-shipyard-route-open`, `-shipyard-route-clicks "x,y;x,y"`(지도 클릭과 같은 선택 경로를 거친 뒤 8초 후 닫음)

![트윈 길찾기와 셔틀 운행](media/twin-shuttle-navigation.gif)

## 이관과 시드

```sh
apps/erp/shipyard-postgres seed_yard_shuttle.py   # 셔틀 정류장·노선·차량·가정 운행 계획 (없는 행만 추가, --reset은 시연값 복원)
apps/erp/shipyard-postgres seed_spatial.py        # 도로망·출입 연결·셔틀 구간 경로 (도로망이 있으면 멈춤, --replace는 다시 만듦)
python3 apps/twin/pipeline/export_spatial.py      # Twin 오프라인 스냅샷 (ERP 로그인 필요)
```

1. Twin `scenery.json`의 `roads` 선분을 교차점과 T자 접점에서 나눠 노드·구간으로 옮긴다(`트윈 도로`, 교량 유지).
2. 남측 생산단지에 빠진 도로 7개를 시설 사이 빈 띠에 보완한다(`배치 기준 보완`, 현장 확인 필요).
   - 남측 축은 해안 방향 22°, 육지 방향 112°이고, 원점은 남측 진입로 끝(917.02, 559.84)이다.
   - 스크립트가 시설과 겹치지 않는지 검사한다(안벽 뿌리부 제외). 목록은 `seed_spatial.SOUTH_ROADS`에 있다.
3. 시설마다 도로에 가장 가까운 외곽선 지점을 출입구로 두고 도로 노드에 잇는다. 정류장은 도로 위 승차 지점에 잇는다. 도로 밖에 있던 `SOUTH-DOCK`·`SOUTH-PIER`는 도로 위로 옮긴다.
4. 셔틀 구간 경로를 차량 최단 경로로 다시 계산한다.

## 검증 (2026-11-28)

| 범위 | 방법 | 결과 |
| --- | --- | --- |
| ERP | `tools/verify erp` | 통과(공간·엔진·운행 시뮬레이션·API 권한, golden vector 일치) |
| Portal 포트 | `node apps/portal/nav/fleet.test.mjs` | ERP vector 412값 일치 |
| Twin | `apps/twin/tools/test.sh` | EditMode 108건 통과(C# 포트 vector 일치, 안내 단계, 시계) |
| 실제 로그인 브라우저 | 아래 하네스와 headless Chrome DevTools, 실제 Portal 로그인 폼 → ERP 토큰 | 시나리오 19건 + 반응형·성능·상세·키보드·reduced motion. 아래 표 참고 |
| 로그인 API 점검 | `tools/smoke_spatial.py --closure-check`(하네스 Portal 경유) | 39/39 |
| Twin 화면 | macOS 빌드를 `-shipyard-route-file -shipyard-guide`로 실행하고 프레임 캡처 | 대기 → 탑승 HUD, 경로 띠·흐름, 버스 주행 확인 |

**하네스**: 로컬 PostgreSQL의 공간·셔틀·시설 행을 복사한 임시 SQLite ERP(8031)와 임시 점검 계정을 썼다. 수정하지 않은 `portal.py`를 8090에 띄워 그 ERP에 연결했다. 실제 로그인·프록시·인증 경로를 그대로 탄다. 사용자 계정과 PostgreSQL에는 쓰지 않았다.

| 시나리오 | 결과 |
| --- | --- |
| 건물·시설 연속 선택, 카메라 이동 중 다른 항목 선택 | 통과(마지막 선택만 남음, 강조 1개) |
| 정류장 카드(실제 편 도착), 버스 카드·추적 | 통과 |
| 출발지 검색, 도착지 지도 클릭 | 통과 |
| 도보 → 대기 → 탑승 → 하차 → 도보 → 도착 | 통과(단계 순서 확인) |
| 시간 탐색 시 탑승자 = 해당 버스 위치 | 통과(0.5 m 이내) |
| 일시정지 유지, ×120 진행, 재시작 | 통과 |
| 카메라 전체 경로·자유·추적·전체 지도, 드래그 → 자유 | 통과 |
| HUD·카드·시뮬레이션 바 겹침 | 없음(데스크톱·태블릿·폰) |
| 안내 종료 후 UI 복원 | 통과 |
| 차량 3D 상세 왕복, WebGL 컨텍스트 1개 | 통과 |
| reduced motion | 전환 1 ms, 경로 즉시 표시 |
| 성능(헤드리스 소프트웨어 GL, 1440×900, ×60 추적) | 정지 카메라 16.7 ms/프레임, 추적 중앙값 16.8~33 ms, p95 117~150 ms(배경 다시 그리기). GPU 브라우저 측정은 하지 않음 |

### 검증하지 못한 항목

- 사용자 본인 계정과 실제 운영 Portal(8080)에서의 브라우저 시나리오. Portal 재시작 뒤 `tools/smoke_spatial.py`로 API를 점검할 수 있다.
- GPU가 있는 실제 브라우저(Mac·iPhone)의 프레임률과 터치 제스처. 핀치는 코드만 있고 실기기 확인이 필요하다.
- Twin WebGL(`/twin/`)에서의 길찾기 안내와 버스 운행 화면. macOS 빌드에서만 캡처했다.
- Twin 지도 선택은 `-shipyard-route-clicks`(같은 선택 코드에 화면 좌표를 넣음)로 확인했다. 실제 마우스·터치 입력은 확인하지 않았다.
- Twin의 정류장·버스 마커 클릭과 카드, '3D 상세' 링크, 표시 토글, 안내 중 카메라 전환은 빌드 화면에서 직접 누르며 확인하지 않았다(컴파일·EditMode만).
- 남측 보완 도로와 가정 운행 계획(첫 출발·회차·정차 30초)의 현장 일치 여부.
