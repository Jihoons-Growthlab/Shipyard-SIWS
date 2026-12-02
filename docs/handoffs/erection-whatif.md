# 탑재 지연 시뮬레이션 인수인계

## 목표와 완료 조건

블록 지연·크레인 정지·작업 중지를 가정하면 탑재 일정, 진수 여유, 도크 예약이 어떻게 바뀌는지 ERP 데이터로 계산하고 포털·도우미에서 보여 준다. 실제 데이터에서 결과가 현장 감각과 맞고, 테스트와 브라우저 확인을 통과하면 완료.

## 브랜치·기준 커밋·수정 범위

- 브랜치 `feature/erection-whatif` (worktree `.claude/worktrees/erection-whatif`), 기준 `638a2b4` (integration/monorepo). 커밋하지 않은 상태로 넘긴다.
- 새 파일: `apps/erp/whatif.py`, `apps/erp/test_whatif.py`, `apps/portal/whatif.html`, `apps/portal/whatif.jpg`, `tools/bench/whatif_probe.py`, `docs/media/portal/erection-whatif.gif`, 이 문서.
- 수정: `apps/erp/app.py`(라우트·입력 캐시), `apps/erp/openapi.py`, `apps/erp/test_app.py`, `apps/portal/portal.py`(`/whatif`, `/whatif.jpg`), `apps/portal/control.html`(호선별 링크 버튼), `apps/portal/index.html`(홈 카드), `apps/assistant/server.py`·`views.py`·`widget.js`·`test_assistant.py`, `tools/design-check.py`(검사 대상에 새 페이지), 문서(README, docs/apps/portal.md·assistant.md, docs/benchmarks.md, docs/changelog.md, docs/spec.md, docs/design-system/portal.md, apps/erp/README.md).

## 완료한 변경과 결정 근거

- **기준 = ERP 탑재 일정 제안**: `resources.erection_schedule()` 결과를 그대로 기준으로 써서 화면의 기준 일정이 ERP 메뉴와 같다(테스트 `test_no_disruption_reproduces_the_erp_schedule`).
- **최소 변경 재배정**: 실제 데이터에서 남은 블록 542개 중 500개가 크레인 계획에 고정돼 있어, 기존 배정은 유지하고 꼭 움직여야 하는 블록만 다시 놓는다. 크레인 용량은 크레인 계획 규칙(시간 겹침 금지, 2교대 07~23시)을 따른다. 기존 탑재 일정 제안의 "크레인당 하루 1블록" 규칙은 실제 데이터(골리앗 하루 9블록)와 맞지 않아 재배정에는 쓰지 않았다.
- **한꺼번에 재배정**: 하나씩 배정하면 꽉 찬 크레인에서 체인 전체가 캠페인 끝까지 밀렸다(이틀 정지 → 162블록 최대 27일). 움직일 블록을 모두 비우고 다시 배정하는 반복으로 바꿔 89블록 최대 2일이 됐다. 고치기 전 방식으로 되돌리면 테스트 2개가 실패하는 것을 확인했다.
- **진수 판정**: 진수일에는 도크에 물을 채우므로 여유 0일 이하를 진수 지연 위험으로 본다.
- **주말**: 현재 크레인 계획은 주말에도 탑재를 배정하므로 기본은 주말 작업 허용, 끄면 다시 배정하는 블록만 주말을 건너뛴다.
- **권한**: `erection_schedule`과 `crane_assignments` 조회 권한이 모두 있어야 한다(없으면 403).
- **성능**: 원격 DB 입력 읽기 0.74초(SQL 19번, 블록 수와 무관), 계산 약 10ms. 입력은 (DB, 캐시 버전)별로 메모리에 두고 ERP 쓰기 시 다시 읽는다. 결과는 기존 버전 캐시에 저장한다.

## 실행한 검사와 결과

- `tools/verify erp portal`: ERP 106개 통과(skip 1), Portal 문법 통과.
- 도우미: `apps/assistant/.venv/bin/python -m unittest discover -s apps/assistant -p 'test_*.py'` 14개 통과.
- `tools/verify design`: 새 페이지는 통과. `apps/portal/index.html`의 내비게이션에 `/equipment/`가 있어 기준 커밋부터 실패한다(이 작업과 무관, 아래 참고).
- 실제 데이터 확인: PostgreSQL을 읽기 전용으로 임시 SQLite에 복사하고 임시 관리자 계정으로 ERP(8036)·Portal(8096)을 띄워 headless Chrome으로 로그인, 예시 실행, 블록 상세, 공유 링크, 잘못된 입력, 390px 모바일, 다크 테마를 확인했다. 콘솔 오류 없음. 도우미 버튼 조회도 같은 ERP로 끝까지 확인했다(모델 없이).
- 성능: `apps/erp/shipyard-postgres ../../tools/bench/whatif_probe.py --runs 20` (원격 DB).

## 미확인 항목과 다음 단계

- 사용자 계정의 실제 Portal(8080)·ERP(8001)에서는 확인하지 않았다. 브랜치를 반영하고 ERP·Portal·도우미를 재시작한 뒤 `/whatif`에서 예시 시나리오를 한 번 실행해 보면 된다.
- 도우미의 자연어 답변(Ollama)은 실행하지 않았다. 질문 라우팅과 모델 없는 요약(`delay_summary`)만 테스트했다.
- 트윈에서 시나리오 결과를 재생하는 연동은 하지 않았다. 블록 상세의 "디지털 트윈에서 보기"는 기준 계획 재생을 연다.
- 기준 커밋의 디자인 검사 실패: 포털 홈 내비게이션에 `장비 모니터링`이 있어 다섯 항목 규칙과 다르다. 규칙을 바꿀지 홈을 고칠지 결정이 필요하다.
- README 규모 표의 테스트 수(ERP 90개 등)는 이번 추가분을 반영하지 않았다. 다음에 측정해 함께 갱신한다.
