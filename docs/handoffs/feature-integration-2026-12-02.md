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
