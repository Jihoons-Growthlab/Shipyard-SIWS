# 3인칭 걸어보기 사원·관리자·임원 프리셋

## 목표와 완료 조건

기존 3인칭 걸어보기에서 사원 / 관리자 / 임원 표시 프리셋을 고르고 같은 야드를 이동한다. 프리셋은 ERP 계정·권한과 무관하다. 전환해도 위치·방향을 유지한다. 사진 3장(사원 기준 모델, 관리자 탑승, 임원 마차)을 실루엣·동작 참고로 쓴다.

## 범위

`apps/twin`만 수정. 커밋·배포는 하지 않았다(작업 시점 HEAD `80ed7ca`, 미커밋 변경).

- `Runtime/Interaction/JoseonFigure.cs`: 인물 모델 3종과 절차형 2본 IK 보행. 보폭 일관화(`StrideScale`, `Crawling`), 기어가기 무릎 고정, 스윙 구간 Hermite 곡선(착지·이륙 시 발 정지).
- `Runtime/Interaction/WalkPresets.cs`(신규): `WalkPresetSpec`(카메라·충돌·속도·선회), `RopeChain`(PBD 체인), 소품(엽전·돈다발·마차), 프리셋 3종 조합.
- `Runtime/Interaction/WalkWorkerView.cs`: 프리셋 전환 호스트. 루트 실제 이동량으로 속도·가속·선회를 계산해 포즈.
- `Runtime/Interaction/WalkAvatar.cs`: ERP 그룹 매핑(`WalkAvatarRoles`) 제거.
- `Runtime/Interaction/OrbitCameraRig.cs`, `YardWalking.cs`: 누구나 선택, 프리셋별 충돌 반경·마차 후방 프로브, 탈것식 조향, 최소 선회 반경, 카메라 보간.
- `Runtime/Dashboard/DashboardShellView.cs`, `Authoring/Dashboard.uxml`, `Dashboard.uss`: 메뉴 라벨과 설명.
- 테스트: `Tests/Editor/WalkPresetTests.cs`(신규), `Tests/PlayMode/HoverAndCameraPlayTests.cs`, `Tests/PlayMode/WalkPresetCapture.cs`(신규, `SIWS_WALK_CAPTURE` 설정 시만 프레임 기록).
- 명세: `apps/twin/docs/yard-hover-camera.md` 3인칭 보기 절.

## 검증

- EditMode 89/89 통과.
- PlayMode 12개 중 9 통과, 1 건너뜀(캡처), 2 실패. 실패는 걷기와 무관하다: `Hover_NamesBlocksFacilitiesAndTheShip`(크레인 Gantry가 hover 대상으로 잡힘), `Yard_PlacedAtStartupThenSimulatedPerHull`(호선 2개 기대, 추가된 SN2050~ 데이터로 12개).
- WebGL 빌드 성공(`tools/build-web.sh`). 이후 빠르게 5 m/s·관리자 4.5·임원 5.5 m/s로 상향, 3인칭 중 스페이스바 차단, 속도 선택(느리게·보통·빠르게) 제거 — 키보드 걷기 1.8 m/s·Shift 질주 8 m/s, 조이스틱 3/4까지 걷기·끝까지 달리기 5 m/s — 반영 후 재빌드.
- PlayMode 캡처로 프리셋별 GIF를 만들어 실제 이동을 확인했다.

## 남은 항목

- Humanoid Rig·Animator Blend Tree·라이선스 확인된 애니메이션 자산은 쓰지 않았다. 대신 저폴리 프리미티브와 코드 IK·속도 블렌드를 쓴다. 사진 수준의 스컬프트·PBR 텍스처·표정 변화는 없다.
- 관리자 프리셋의 기어가는 사원이 탑승자 다리와 그림자에 가려 잘 보이지 않는다.
- 채찍 끝은 가는 선이라 원거리에서 잘 안 보인다. 브라우저(Portal `/twin/`)·실기기 모바일 확인은 하지 않았다.

## 걸어보기 시작점과 사원 표시 보완

- `integration/monorepo`, 기준 `9a8b3e4`. Claude가 Herdr에서 Twin 보행 코드를 수정했고, Codex가 변경을 검토했다.
- 사원에 안전모·반사 조끼·장갑·작업화를 추가했다. 시작 핀은 걸을 공간이 확보된 지점을 가리키며 주변 바닥으로 보정되면 이를 표시한다. UI 위에서 클릭을 떼거나 걸을 수 없는 곳을 눌러도 선택 상태를 유지한다.
- 리뷰에서 바다 클릭이 안벽 쪽으로 보정되는 경로를 발견해 Claude에 수정 요청했다. 바다 높이의 레이 충돌을 인접 지면 검색 전에 제외했다.
- EditMode 122개, 보행 관련 PlayMode 8개 통과. PlayMode 캡처로 사원의 측면·후면 및 보행 모션을 확인했다.
- WebGL 빌드 성공. 로컬 포털 `/twin/` 응답과 빌드한 WASM이 제공되는 것을 확인했다. 브라우저에서의 조작과 모바일 터치 입력은 추가 확인이 필요하다.
