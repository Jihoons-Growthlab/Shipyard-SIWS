# 야드 셔틀 · 공간 데이터 · 길찾기 · 운행 시뮬레이션 인수인계

설계·API·검증 결과의 원문은 [공간 데이터·길찾기·셔틀 운행](../spatial-routing.md)이다. 이 문서는 작업 상태와 이어서 할 일만 적는다.

## 상태 (2026-11-28)

- 완료한 작업:
  - ERP 공통 도로망(이관·남측 보완·편집)
  - 길찾기 엔진(도보·차량·도보+셔틀, 환승)
  - 셔틀 운행 모델(차량 운행 계획·정차 시간, 가정 표시)과 운행 시뮬레이션
  - 포털 `/shuttle/` 네비게이션 작업 화면
  - 트윈 정류장·버스 운행·길찾기 안내
- 작업 위치: 공유 작업 트리 `integration/monorepo`(기준 `3de488d`). 미커밋이며, 다른 세션 변경과 섞여 있다.

## 내 변경 범위

| 앱 | 새 파일 | 수정한 기존 파일 |
| --- | --- | --- |
| ERP | `shuttle.py` `shuttle_sim.py` `shuttle_sim_vectors.py` `spatial.py` `routing.py` `seed_yard_shuttle.py` `seed_spatial.py` `test_shuttle.py` `test_shuttle_sim.py` `test_spatial.py` | `app.py`(모듈 등록, `/api/route`, `/api/shuttle_positions`, 업그레이드) `menus.py` `auth.py`(`SIGNED_IN`) |
| Portal | `shuttle.html` `nav/motion.js` `nav/spatial.js` `nav/clock.js` `nav/fleet.js` `nav/navigation.js` `nav/camera.js` `nav/fleet.test.mjs` | `portal.py`(셔틀 줄과 `/shuttle/nav/*.js` 경로만) `vehicle3d.js`(셔틀 3종) |
| Twin | `Runtime/Routing/YardSpatialData.cs` `YardSpatialView.cs` `YardTrafficView.cs` `ShuttleSimulation.cs` `MapMarkerLayer.cs` `Runtime/Dashboard/DashboardRouteFinder.cs` `Tests/Editor/YardSpatialTests.cs` `ShuttleSimulationTests.cs` `Resources/ShipyardTwin/spatial.snapshot.json` `pipeline/export_spatial.py` | `Authoring/shipyard.build.json`(구성요소) `Runtime/Detail/ObjectDetailBuilder.cs`(셔틀 정류장·버스 상세) `docs/project-map.md`(행 1개) |
| 공통 | `docs/spatial-routing.md` `shared/contracts/fixtures/shuttle_sim_vectors.json` `tools/smoke_spatial.py` `docs/media/portal/shuttle-*.gif` `docs/media/twin-shuttle-navigation.gif` | `shared/contracts/README.md`(공간·셔틀 절) `README.md`(11-28 기록) `docs/demo.md`(절 추가) |

다른 세션 파일:
- **`DashboardShellView.cs`와 `OrbitCameraRig.cs`만 추가식으로 수정했다.**
  - `DashboardShellView`: `AddControl`·`RemoveControl`, `AddSidePanel`·`RemoveSidePanel`(여유 영역 계산)을 더했다. 기존 줄은 바꾸지 않았다.
  - `OrbitCameraRig`: `SetGoals`와 `WalkStart`(다음 걷기 시작점, 한 번 쓰고 지움)를 더했다. `SetWalking`의 `TryBegin(_pivot, …)` 한 줄만 `WalkStart ?? _pivot`으로 바꿨다.
- 새 파일 `Runtime/Dashboard/WalkStartPicker.cs`(걸어보기 시작점 선택, `shipyard.build.json` Panel 구성요소), `HangulComposer.cs`(WebGL 한글 자모 조합, 길찾기 입력칸에만 연결)와 `Tests/Editor/HangulComposerTests.cs`.
- `Dashboard.uxml`·`.uss`, `YardScenery.cs`, `scenery.json`, `generate_scenery.py`, `map.html`, `index.html`, `AGENTS.md`·`CLAUDE.md`·`docs/ai-workflow.md`는 건드리지 않았다.

## 데이터 (로컬 PostgreSQL에 반영됨)

- 도로 노드 68, 구간 74, 출입 연결 41이다. 셔틀 구간 7개는 모두 `야드 도로`다.
- 운행 계획 4건(SB-01~04, `가정`)이 있다. SB-05는 정비 중이라 계획이 없다.
  - 2026-11-28: 21:49 이후·06:30 이전에 운행이 없어 밤에는 버스가 모두 '운행 종료'였다. 노선마다 첫 차량(SB-01 A, SB-03 B)이 00:01~23:30 야간 포함 운행하도록 계획을 바꿨다(가정). SB-02·SB-04는 주간 증차다. 노선 공시 시간(06:30~21:30 등)은 주간 시간표로 그대로 둔다.
- 정차 시간은 비어 있어 30초로 가정한다.
- `seed_yard_shuttle.py`는 이제 없는 행만 추가한다.
  - 예전처럼 다시 실행해 남측 정류장 이동과 도로 경로를 되돌리는 일이 없다.
  - 그 사고는 이번 작업 중에 한 번 있었고 `seed_spatial.py --replace`로 복구했다.

## 실행 중인 서버

- ERP(8001)·Portal(8080)을 새 코드로 다시 시작해야 새 경로가 열린다. `/shuttle/nav/*.js`, `/api/shuttle_schedule`, `/api/shuttle_positions`, `/api/route`의 편 기반 셔틀이 해당한다.
- Twin `Builds/ShipyardTwin.app`과 `Builds/WebGL`은 이 작업 트리로 다시 빌드했다. 다른 세션의 미커밋 변경도 들어 있다.

## 다음 단계

1. 본인 계정으로 점검한다.
   - `python3 tools/smoke_spatial.py --closure-check`를 실행한다.
   - 브라우저 `/shuttle/` › 길찾기에서 안내를 끝까지 진행해 본다.
   - `/twin/` › 길찾기에서 같은 출발·도착을 넣고 두 화면이 같은지 본다.
2. 운행 계획·정차 시간을 현장 값으로 바꾸고 `data_basis=확정`으로 표시한다. ERP 관리 › 야드 셔틀 › 차량 운행 계획에서 한다.
3. 남측 보완 도로를 현장에서 확인하고 `data_source=현장 확인`으로 바꾼다.
4. Twin scenery 도로를 ERP 도로망에서 생성한다. `YardScenery`·`generate_scenery.py` 담당 세션과 조율이 필요하다.
5. 크레인·트랜스포터·작업자에도 같은 방식을 적용한다. `SimulationClock`을 공유하고, ERP에서 편이나 작업 구간을 생성하며, 클라이언트 포트는 golden vector로 검증한다.
