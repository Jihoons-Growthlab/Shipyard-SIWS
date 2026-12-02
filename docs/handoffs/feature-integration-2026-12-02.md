# 기능 3개 브랜치 통합 (2026-12-02)

## 범위

미커밋으로 남아 있던 worktree 3개를 각자 브랜치에 커밋하고 `integration/features`에서 합친 뒤 `integration/monorepo`를 fast-forward했다.

| 브랜치 | 커밋 | 기능 | 기록 |
| --- | --- | --- | --- |
| `feature/hull-progress` | `a261ec4` | 호선 진척 대시보드 `/hull-progress/` | [hull-progress](hull-progress.md) |
| `feature/erection-whatif` | `317942d` | 탑재 지연 시뮬레이션 `/whatif`, 생산관리자–협력사 흐름 `/work` | [erection-whatif](erection-whatif.md), [production-subcontractor-flow](production-subcontractor-flow.md) |
| `feature/equipment-alerts` | `fe5d2ad` | 설비 이상 알림 `/equipment/alerts` | [equipment-alerts](equipment-alerts.md) |

## 결정

- 충돌(`app.py`, `index.html`, `tools/design-check.py`, 포털 문서 2개)은 양쪽을 모두 살렸다. 호선 진척 카드는 what-if 브랜치의 권한별 카드 표시(`offer`)를 따라 `hull_progress`·`erection_plans`·`erection_records` 조회 권한이 있고 협력사 계정이 아닐 때만 보인다.
- 설비 이상 알림은 인수인계에 적힌 연결 diff(`portal.py`의 import·`ALERTS`·GET/POST 처리·감지 스레드)와 홈 카드를 적용했다. 카드는 장비 모니터링과 같이 협력사 계정에는 숨긴다. `tools/verify portal`이 `test_equipment_alerts`를 함께 실행한다.
- 협력사 계정의 조회 경로는 `fieldwork.CONTRACTOR_ROUTES`로 좁혀지므로 전체 호선 집계(`/api/hull_progress_dashboard`)는 403이다. 이 조건을 `test_hull_progress_dashboard`에 고정했다.
- 기존 디자인 검사의 홈 내비게이션 실패는 hull-progress 브랜치의 정리로 해소됐다.
- 공유 폴더의 다른 세션 미커밋 변경(공용 스킬, README·changelog 각 1줄)은 커밋하지 않고 fast-forward 뒤 그대로 다시 적용했다.

## 검증

- `tools/verify erp portal design`: ERP 114건(1건 건너뜀), 알림 26건, 디자인 토큰·페이지 10개 통과. 도우미 테스트 14건 통과.
- `tools/browser_smoke.py` 기본·`--scenario whatif` 모두 통과(통합 worktree 대상).
- 임시 SQLite ERP + 통합 포털에서 HTTP로: 새 화면 4개 200, 비로그인 데이터 401, 생산 계정 호선 진척·알림·조치 목록 200, 조회 전용 계정 호선 진척·시뮬레이션 403.
- 실제 환경: ERP 8001·포털 8080·도우미 8787을 새 코드로 재시작. 새 화면 200, 비로그인 401, 원격 PostgreSQL에 협력사 표 4개 생성 확인. 호선 진척 집계를 원격 DB에서 읽기 전용으로 실행: 17개 호선, 첫 호출 232ms·이후 29~40ms, 합계 블록 975·완료 433·지연 77.

## 남은 항목

- 사용자 계정으로 실제 로그인해 화면을 확인하지 않았다.
- 협력사 흐름 사용 전 관리자 설정: 협력사 그룹에 「협력사 작업」 등록 권한, 계정–협력사 연결, 작업지시 배정.
- 설비 이상 알림: 관리자가 장비 수집을 시작한 뒤 훈련 1회로 실제 InfluxDB 조회·NCR 초안을 확인. 알림 보관 정책은 없다.
- 도우미의 시뮬레이션 자연어 답변(Ollama)과 원격 DB의 `fieldwork_probe` 측정은 아직 하지 않았다.
- README 규모 표의 테스트 수는 갱신하지 않았다.

## README 「12월 2일 화면과 업무 흐름」과 시연 GIF

- Codex가 README 절, `docs/ai-workflow.md`, 하네스 그림 문구를 작성하고 GIF 3개(`home-cards`, `hull-progress-3d`, `equipment-alerts`)를 만든 뒤 토큰 소진으로 멈췄다. Claude가 이어서 마무리했다.
- `docs/media/portal/subcontractor-work.gif`: 임시 SQLite ERP·포털·헤드리스 Chrome(390px)에서 임시 협력사 계정으로 로그인 → `/work` → 변경 내용 확인 → 지연 회신 → 일일 작업 완료 회신(공수 12.5시간)을 녹화했다. 실제 DB와 계정은 쓰지 않았다. 녹화 스크립트는 `tools/browser_smoke.py`의 `fixture`·`serve`를 재사용한 일회성 스크립트라 저장소에 넣지 않았다.
- 트윈 사원 보행 GIF는 만들지 못했다. `WalkPresetCapture` PlayMode 테스트를 돌리려 했으나 Unity 에디터가 프로젝트를 열고 있어 batchmode가 거부됐고, 복제한 프로젝트에서는 라이선스 클라이언트 연결(`LicenseClient-hoon` 채널)이 반복 실패했다. README의 해당 칸은 GIF 대신 [보행 검증 기록](twin-walk-presets.md)으로 연결했다.
- `tools/readme_diagrams.py` 문구 변경에 맞춰 `docs/media/readme/ai-harness.svg`를 다시 생성했다.
- 검증: README의 로컬 링크 전부 존재, `tools/verify portal design` 통과(포털 29건, 디자인 토큰 147개), `tools/test_handoffs.py` 4건·`tools/test_pre_push.py` 13건 통과, `tools/pre_push.py --base 9a8b3e4` 차단 없음.
- 커밋은 작업 단위로 나눴다: 트윈 보행, 포털 홈 카드 표지, 공용 스킬·푸시 검사·훅, README·GIF. 푸시는 하지 않았다.

### 남은 항목

- 트윈 사원 보행 GIF: Unity 에디터를 닫고 `SIWS_WALK_CAPTURE=<폴더> <Unity> -batchmode -projectPath apps/twin/unity -runTests -testPlatform PlayMode -testFilter ShipyardTwin.Tests.WalkPresetCapture`로 프레임을 뽑아(`Worker`·`Follow` 폴더) GIF로 묶은 뒤 README 칸에 연결한다.
- `apps/portal/.env.example`(미추적)은 샌드박스가 `.env.*` 읽기를 막아 내용을 확인하지 못해 커밋하지 않았다.
- `generated_images/`, `.claude/worktrees/`는 커밋 대상이 아니다.
