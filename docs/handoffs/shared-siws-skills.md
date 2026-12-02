# 공용 SIWS 스킬과 검증 도구

- 기준은 `integration/monorepo`의 `638a2b4`다. 변경 범위는 공용 스킬, Claude 명령, 검증 도구, 하네스 문서다.
- Claude와 Codex가 같은 `.agents/skills/`의 푸시 준비, 권한 검토, 브라우저 스모크, 서비스 점검을 사용한다. 관련 진입점과 작업 기록 규칙은 [공통 작업 절차](../ai-workflow.md#공용-스킬)에 있다.
- `python3 -B tools/handoffs.py [작업명]`으로 로컬 worktree의 기록을 찾는다. 이 기록과 해당 worktree의 변경분을 읽고 결과를 원래 위치에 갱신한다.
- Mac의 로컬 Git에는 검사 전용 pre-push 훅이 연결되어 있다. 대상 브랜치에서 새로 보내는 커밋을 검사하고, 문서 갱신은 푸시 준비 스킬에서 수행한다. 훅 설치는 체크아웃별로 관리한다.

## 검증 결과

- `python3 -B tools/test_pre_push.py` 3건 통과. 새 브랜치의 원격 기준, 후속 커밋에서 삭제한 합성 비밀, 값 미출력, 유효하지 않은 기준 ref를 확인했다.
- `python3 -B tools/browser_smoke.py` 통과. 임시 SQLite와 계정으로 포털 로그인과 관제 상세, 권한 제한, 390px ERP를 확인했다.
- `python3 -B tools/browser_smoke.py --scenario whatif --repo .claude/worktrees/erection-whatif` 통과. 관제 모바일 상세 제목, 선택 블록 전달, 마지막 조건·결과·공유 주소 정리, 제한 계정의 API 차단을 확인했다.
- `tools/verify erp portal` 통과. ERP 91건 중 90건 통과, PostgreSQL 전용 검사 1건 건너뜀. 포털 Python 문법 통과.
- `tools/verify design`에는 기존 포털 홈 전역 내비게이션 불일치가 남아 있다.

## 다음 담당자가 확인할 항목

새 Claude·Codex 세션에서 스킬 검색과 명령 로딩을 확인한다. 업체 두 곳의 데이터 격리는 해당 기능의 권한 변경 시 `siws-auth-review`로 검증한다. 현재 스모크의 역할 검사는 메뉴와 API 접근 제한을 다룬다.

## 독립 검수 (Claude, 2026-12-02)

범위는 공용 스킬 4개, Claude 명령 5개, `tools/pre_push.py`·`git-hooks/pre-push`·`test_pre_push.py`, `tools/browser_smoke.{py,mjs}`, `tools/handoffs.py`, 관련 안내 문서다. 기준은 공유 폴더 `integration/monorepo` `638a2b4`와 그 위의 미커밋·미추적 변경이다. 다른 worktree(`equipment-alerts`, `erection-whatif`, `hull-progress`)의 파일은 바꾸지 않았고, what-if 스모크의 대상으로 읽기만 했다.

### 발견 사항

1. **훅 설치가 fail-open이었다.** `.git/hooks/pre-push`가 `../../tools/git-hooks/pre-push`를 가리키는 심볼릭 링크였다. 원본이 사라지면 Git은 훅이 없는 것으로 보고 건너뛴다. 재현: 임시 저장소에 같은 방식으로 설치하고, 합성 토큰을 커밋한 뒤 `tools/git-hooks/pre-push`를 옮기고 푸시했다. 결과는 `* [new branch] leak -> leak`으로, 비밀이 원격에 올라갔다.
2. **처음 푸시하는 브랜치 검사가 느렸다.** 파일 하나마다 `git cat-file`을 3번 실행했다. 원격 추적 ref가 없는 원격에 처음 푸시하거나 URL로 푸시하면 전체 기록을 검사하는데, 이 저장소(17커밋)에서 87초가 걸렸다. 결과는 정확했다.
3. **스모크가 검사하지 않는 범위까지 문서에 적혀 있었다.** 이 기록의 "메뉴와 API 접근 제한을 다룬다"와 달리, 스모크는 API 상태 코드만 확인하고 메뉴 노출은 보지 않았다. changelog의 "역할별 로그인·권한"은 업체별 데이터 격리까지 확인한 것으로 읽힐 수 있었다.
4. **스모크의 격리가 코드 경로에 기대고 있었다.** Chrome·Node 자식 프로세스의 환경에서만 `SHIPYARD_*`·`SIWS_*`를 지웠고, 같은 프로세스에서 도는 ERP·포털에는 호출한 셸의 설정이 그대로 남았다. 지금 경로에서 실제 DB·Redis·Influx를 읽는 곳은 없었다. 다만 앞으로 코드가 바뀌면 운영 설정을 쓸 수 있는 구조였다.
5. **서비스 점검 스킬에 실행할 명령이 없었다.** "포트 연결과 실제 `SELECT 1`을 구분한다"는 원칙만 있었다. 오늘(12/02) 장애에서는 55432 TCP 연결은 성공했지만 PostgreSQL이 첫 응답을 주지 않았다(Docker Desktop의 포트 프록시만 살아 있는 상태). 로그인 503도 포털이 ERP에 닿지 못한 경우와 ERP가 저장소에서 실패한 경우가 본문만 다르고 구분 방법이 적혀 있지 않았다.
6. **확인했지만 문제가 없던 항목**
   - 기존 브랜치·새 브랜치·여러 ref·삭제 ref·merge 커밋·뒤 커밋에서 지운 비밀 모두 차단된다.
   - 가져오지 않은 원격 끝, 읽을 수 없는 객체, 잘못된 기준 ref는 종료 코드 2로 막힌다.
   - linked worktree에서는 메인의 검사기를 쓰고, 그것도 없으면 푸시를 막는다.
   - 비밀 값은 출력되지 않는다.
   - `handoffs.py`는 다른 worktree의 미추적 기록과, 이름은 같지만 브랜치마다 내용이 다른 기록을 각각 찾는다.
   - 스모크는 `127.0.0.1:0` 임시 포트를 쓴다. 실패(가짜 node 종료 1)와 70초 제한(가짜 node 무한 대기) 뒤에도 Chrome·서버가 남지 않는다.

### 수정 내용

- **`tools/pre_push.py`**
  - 커밋마다 `diff-tree --raw` 한 번으로 바뀐 파일의 blob을 모은다. 같은 blob은 한 번만 보고, `git cat-file --batch-check`/`--batch` 프로세스 하나로 크기와 내용을 읽는다.
  - 판정 조건(경로 규칙, 서명, 8MiB)은 그대로다.
  - 읽기에 실패하면 git을 종료하고 종료 코드 2로 끝낸다.
- **`.git/hooks/pre-push`(이 Mac의 로컬 설정)**: 심볼릭 링크를 같은 내용의 실행 파일 복사본으로 바꿨다. 되돌리려면 `ln -sf ../../tools/git-hooks/pre-push .git/hooks/pre-push`. `tools/git-hooks/pre-push`는 바꾸지 않았다.
- **`tools/test_pre_push.py`**: 3건에서 12건으로 늘렸다. 추가한 경우는 다음과 같다.
  - 기존 브랜치, 여러 ref와 삭제 ref, merge 커밋에 넣은 비밀
  - 가져오지 않은 원격 끝, 지워진 객체, 8MiB 초과
  - 임시 bare 원격으로 실제 `git push`: 메인 체크아웃의 차단과 정상 푸시, linked worktree의 메인 검사기 사용과 검사기가 없을 때 차단, 훅 원본을 지워도 설치된 복사본이 동작하는지
- **`tools/test_handoffs.py`(신규)**: 임시 저장소와 worktree 2개로 4건을 확인한다. 같은 이름·다른 내용의 기록, 같은 내용의 중복 제거, 다른 worktree의 미추적 기록, 일치하는 기록이 없을 때의 종료 코드.
- **`tools/browser_smoke.py`**: 시작할 때 프로세스 환경에서 `SHIPYARD_*`·`SIWS_*`를 지운다.
- **`tools/browser_smoke.mjs`**: 조회 전용 계정의 ERP 메뉴에 `작업지시·실적`이 보이고 크레인 메뉴가 없는지 확인을 추가했다.
- **문서**
  - `docs/ai-workflow.md#푸시-전-검사`: ref별 검사 범위, 실패 조건, 복사 설치 명령, 탐지 한계(일반 문자열·커밋 메시지·`prod.env`류·미등록 토큰, 남은 원격 추적 ref)를 적었다.
  - `siws-browser-smoke` SKILL.md: "메뉴·API 접근 제한"과 "업체별 데이터 격리"를 나눠 적었다. 격리는 해당 브랜치의 ERP 테스트(`feature/erection-whatif`의 `SubcontractorFlowTest`)와 `siws-auth-review`로 확인한다.
  - `siws-service-check` SKILL.md: 503 본문 구분, Docker 포트 프록시 주의, TCP 확인과 읽기 전용 `SELECT 1` 명령(예외 종류만 출력)을 추가했다.
  - `docs/changelog.md`: 확인 범위 문구를 실제 검사 범위에 맞췄다.
- **중복 정리**
  - 스킬 4개는 `.agents/skills/<이름>/SKILL.md`가 원본이고, `.claude/commands/`는 그 파일을 읽으라는 한 줄만 둔다.
  - 작업 기록 규칙의 원본은 `docs/ai-workflow.md`다. `/siws-handoff`, `AGENTS.md`, `CLAUDE.md`는 그곳을 가리키기만 한다.
  - 푸시 훅 설명은 `ai-workflow.md`에만 두고 `siws-pre-push`는 링크한다.

### 실행한 검사와 결과

| 검사 | 결과 |
| --- | --- |
| `python3 -B tools/test_pre_push.py` | 12건 통과 |
| `python3 -B tools/test_handoffs.py` | 4건 통과 |
| 전체 기록 검사(17커밋, `check(rev-list HEAD)`) | 87.0초 → 5.1초, 둘 다 차단 0건 |
| 설치된 훅을 메인·`erection-whatif` worktree에서 직접 실행 | 둘 다 메인 검사기로 `Checked 0 outgoing commit(s)`, 종료 코드 0 |
| `python3 -B tools/browser_smoke.py` | PASS 2단계 |
| `python3 -B tools/browser_smoke.py --scenario whatif --repo .claude/worktrees/erection-whatif` | PASS 4단계(390px 상세 제목, 블록 전달, 마지막 조건 삭제 후 결과·URL 정리, 조회 계정 메뉴·API 제한) |
| 위 두 스모크를 가짜 `SHIPYARD_DATABASE_URL`·`SHIPYARD_REDIS_URL`·`SIWS_INFLUX_URL`을 설정한 셸에서 실행 | 둘 다 통과, 남은 프로세스 없음 |
| 새 headless Claude 세션(`claude -p`)에서 `/siws-pre-push`, `/siws-auth-review`, `/siws-browser-smoke`, `/siws-service-check`, `/siws-handoff` | 앞의 4개는 해당 `.agents/skills/*/SKILL.md`, handoff는 `docs/ai-workflow.md`를 읽음. `/siws-service-check`는 첫 시도에서 파일을 열지 않았다가(haiku 응답 편차) 재시도 2회는 모두 SKILL.md를 읽음 |
| 서비스 점검 `SELECT 1` 명령 | `PostgreSQL SELECT 1 실패: ConnectionTimeout`(주소·비밀번호 미출력). 같은 시각 Ollama 200. 12/02 Windows Docker 장애가 아직 이어지는 상태라 성공 경로는 확인하지 못함 |
| `tools/verify erp portal` | ERP 91건 실행, 1건 건너뜀(PostgreSQL 전용), 나머지 통과. 포털 문법 통과 |
| `tools/verify design` | 실패 1건: `apps/portal/index.html global navigation differs`. 이 파일은 공유 폴더에서 수정되지 않았고 기준 `638a2b4`에서도 같은 메시지가 나서 이번 변경과 무관 |
| `git diff --check`, 미추적 파일 공백 검사 | 통과 |

### 남은 확인

- Codex 쪽 확인이 남아 있다.
  - Codex 세션에서 네 스킬이 검색되는지
  - Codex 샌드박스에서 `test_pre_push.py`, `test_handoffs.py`가 도는지: 임시 저장소에 쓰고 `git worktree add`를 쓴다.
  - Claude 세션 샌드박스는 `.git/hooks` 쓰기를 막아서, 훅 교체는 승인을 받아 샌드박스 밖에서 했다.
- 같은 맥락에서 따로 고칠 항목
  - `.agents/skills/source-command-siws-audit`가 있지도 않은 `.Codex/settings.json`을 점검하라고 한다.
  - `.codex/hooks.json`이 공유 폴더 절대 경로를 써서, worktree에서 일하는 Codex의 Stop 검사가 공유 폴더 변경분을 본다.
- 서비스 점검의 성공 경로(`SELECT 1 OK`)는 Windows Docker를 복구한 뒤 같은 명령으로 확인한다. 운영 서비스 재시작과 실제 DB 변경은 하지 않았다.
- 업체 A/B 데이터 격리는 `feature/erection-whatif`의 `SubcontractorFlowTest`가 다룬다. 공유 스모크에 업체 시나리오를 넣으려면 그 브랜치를 반영한 뒤 진행한다.
- `test_pre_push.py`와 `test_handoffs.py`는 `tools/verify`의 범위에 들어 있지 않아 따로 실행해야 한다.
- 커밋·원격 푸시·배포는 하지 않았다.

## 추가 검수: 우선순위와 모델 선택 (Claude, 2026-12-02)

이 세션은 Opus로 실행 중이었고, 실행 중에는 모델을 바꿀 수 없다. 그래서 작업을 나눴다.
- **Sonnet 하위 에이전트:** 지침·프롬프트 비교(P2)를 읽기 전용으로 맡겼다.
- **이 세션(Opus):** 비밀 검사 경로, worktree 검사, 업체 권한·캐시(P0/P1)를 직접 봤다.
- **Haiku:** 명령 로딩 확인처럼 판단 범위가 좁은 확인에 썼다.

### P0: 비밀 누출, 업체 간 노출, 실패한 검사가 통과로 표시됨

1. **worktree에서 Codex Stop 훅이 통과로 끝났다.**
   - 원인: `.codex/hooks.json`은 메인 체크아웃의 `check.py`를 절대 경로로 부르고, `check.py`는 `CLAUDE_PROJECT_DIR`이 없으면 스크립트 위치(메인)를 루트로 잡았다.
   - 재현: 임시 저장소의 중첩 worktree에 공백 오류를 넣었다. worktree에서는 `git diff --check`가 2를 내는데, 같은 위치에서 Codex 방식(`CLAUDE_PROJECT_DIR` 없음)으로 실행한 Stop 훅은 0을 냈다.
   - 수정: 두 사본(`.claude/hooks/check.py`, `.codex/hooks/check.py`, 내용 동일)에 `project_root()`를 넣었다. `CLAUDE_PROJECT_DIR`이 있으면 지금처럼 그것을 쓰고, 없으면 훅 입력의 `cwd` 또는 현재 폴더의 `git rev-parse --show-toplevel`을 쓴다. 저장소 밖이면 이전처럼 스크립트 위치를 쓴다.
   - 수정 후: worktree 2(차단), 깨끗한 메인 0, `CLAUDE_PROJECT_DIR=worktree` 2, worktree의 문법 오류 파일 PostToolUse 차단.
2. **`pre_push.py --base`가 항상 HEAD만 검사했다.** `siws-pre-push`는 "확인한 브랜치를 푸시"하라고 하므로, 다른 브랜치를 푸시하면 수동 검사가 엉뚱한 커밋을 통과시켰다. 설치된 Git 훅은 푸시 ref 기준이라 이 문제가 없다.
   - 재현: HEAD는 깨끗하고 `other` 브랜치에 `id.key`가 있을 때 `--base`가 0을 냈다.
   - 수정: `--head <ref>`(기본 HEAD)를 추가하고, 스킬 4단계 명령에 `--head <푸시할 브랜치>`를 넣었다. 없는 ref는 2로 막는다.
3. **업체 간 노출은 재현되지 않았다.** `feature/erection-whatif` worktree에서 캐시 키를 감사했다.
   - 협력사 조회는 `scope:<업체>:<표>`, 검색은 `search:<범위>:…`, 우리 팀 작업은 `my_work:<업체>:<날짜>` 키를 쓴다.
   - 범위가 키에 없는 `action_items`·`erection_whatif`·`crane_activity`는 협력사 계정이 먼저 403 또는 400으로 거부된다.
   - `SubcontractorFlowTest` 3건 통과.

### P1: 업무 흐름 회귀, 잘못된 worktree 검사, 다음 세션이 기록·스킬을 못 찾음

1. **worktree에서 시작한 세션은 공용 스킬·명령을 찾지 못한다.** 공용 스킬, 명령, `tools/handoffs.py`가 공유 폴더에만 있고 추적되지 않아, 기존 worktree 3곳에는 없다.
   - 재현: 새 `claude -p "/siws-handoff …"`가 공유 폴더에서는 `docs/ai-workflow.md`를 찾고, `equipment-alerts` worktree에서는 `NO-COMMAND`를 냈다.
   - 커밋 없이는 해결되지 않아 코드는 고치지 않았다. `ai-workflow.md#공용-스킬`에 이 제약을 한 문장으로 적었다.
   - 반영하려면 `integration/monorepo`에 커밋한 뒤 각 기능 브랜치에 병합해야 한다(사용자 결정).
   - 그 전까지 worktree 세션은 공유 폴더의 `python3 -B <공유 폴더>/tools/handoffs.py`로 기록을 찾을 수 있다. 푸시 훅은 메인 검사기로 이미 동작한다.
2. **스킬 3개가 Claude 쪽에서 안 보였다.** `ai-workflow.md`는 "Claude는 대응 명령으로 같은 SKILL.md를 읽는다"고 했지만 `siws-erp-read-api`·`siws-portal-ui`·`siws-twin-change`에는 명령이 없다. `AGENTS.md`도 이 셋을 언급하지 않았다.
   - 수정: 같은 문장과 `AGENTS.md` 9행에 세 스킬을 넣었다. 명령은 새로 만들지 않았다.
3. **Codex 감사 스킬이 없는 경로를 가리켰다.** `source-command-siws-audit`는 존재하지 않는 `.Codex/settings.json`을 점검하라고 했다.
   - 수정: 점검 대상을 `.codex/config.toml·hooks.json`, `.agents/skills`로 바꾸고, 이전 명령에서 옮겨 오며 남은 영어 안내를 지웠다.
4. **감사·검사 명령의 대상이 빠져 있었다.**
   - `/siws-audit`가 실제 규칙이 있는 `AGENTS.md`를 대상에서 뺐다.
   - `/siws-check`가 `design` 범위를 몰랐다.
   - 두 명령의 대상 목록을 고쳤다.

### P2: 중복 지침, 긴 프롬프트, 사용법

- **수정**
  - `CLAUDE.md` 4행: `AGENTS.md`와 같은 안내라 삭제했다.
  - `ai-workflow.md`: 임의의 한 건만 가리키던 "진행 중인 참고 기록" 문장을 삭제했다. 목록은 `handoffs.py`가 대신한다.
  - `/siws-check`: 3행의 Unity 절차를 `siws-twin-change` SKILL.md 링크로 바꿨다. 지운 project-map, `build-web.sh`, `/twin/` 확인은 그 스킬에 모두 있다.
  - `/siws-handoff`: 한 문단을 두 문장으로 줄이고 "커밋하지 않는다"를 넣었다.
  - `siws-pre-push` 4단계를 줄였다.
  - `siws-browser-smoke`의 브랜치·테스트 이름 고정을 일반 표현으로 바꿨다.
  - "공용 작업 기록"을 "작업 기록"으로 통일했다.
- **각 프롬프트 첫 단계에 허용 범위를 한 문장씩 합쳤다.** 새 절은 만들지 않았다.
  - `siws-pre-push`: 커밋·푸시는 요청할 때만
  - `siws-auth-review`: 임시 SQLite·테스트 계정만
  - `siws-service-check`: 요청된 서비스만 점검하고, 복구는 요청할 때만
  - `/siws-check`: 검사만
  - `/siws-audit`, Codex 감사: 점검만 요청하면 고치지 않음
- **채택하지 않은 Sonnet 제안**
  - `AGENTS.md` 5행의 SQL 규칙을 스킬 링크로 대체: 기준 커밋의 전역 규칙이라 유지했다.
  - `/siws-check` 6행 "테스트 수집" 문장 삭제: 의미를 확인하지 못해 유지했다.
  - `siws-audit`와 Codex 감사의 본문 통합: 제품별 설정 파일이 달라 유지했다.
  - `apps/twin/AGENTS.md` 경로 표기 정리: 이번 범위 밖이다.
- **모델 선택 기준**은 `docs/ai-workflow.md#모델-선택` 한 곳에 표로 넣었다. 공용 SKILL.md에는 모델을 적지 않았다.

### 명령별 모델 설정 확인

- 저장소 밖 임시 프로젝트에 명령 두 개를 만들어 확인했다(Claude Code 2.1.333).
  - `model: haiku`가 있는 `/probe`는 `claude-haiku-5-5`만 썼다.
  - 설정이 없는 `/plain`은 기본 `claude-opus-5-5`를 썼다.
- 적용은 되지만 명령마다 판단 범위가 달라 넣지 않았다. 예를 들어 `/siws-handoff`는 조회면 Haiku, 갱신이면 Sonnet이 맞다. 전역 기본 모델도 그대로다.

### 작업별 권장 모델

| 작업 | 권장 | 이유 |
| --- | --- | --- |
| `/siws-handoff` 조회, 변경 파일 분류, 검사 결과 요약 | Haiku | 정해진 명령 출력만 읽으면 되고 판단 범위가 좁다 |
| `/siws-browser-smoke`, `/siws-service-check`, `/siws-check`, 문서·README 갱신 | Sonnet | 절차가 정해져 있고 실패 지점 해석과 문서 작성이 필요하다 |
| `/siws-pre-push` | Sonnet, 비밀이 차단되거나 새 브랜치 기준이 애매하면 Opus | 문서 갱신은 정형 작업이지만, 빠지는 커밋 경로 판단은 보안 결과에 직결된다 |
| `/siws-auth-review` | Opus | 업체 범위·세션·캐시가 얽혀 재현 조건을 직접 설계해야 한다 |
| 지침·프롬프트 중복 점검(`/siws-audit`) | Sonnet | 여러 파일을 비교하지만 고칠 범위가 문구에 한정된다 |

### 실행한 검사와 결과

| 검사 | 결과 |
| --- | --- |
| `python3 -B tools/test_pre_push.py` | 13건 통과(`--head` 사례 추가) |
| `python3 -B tools/test_handoffs.py` | 4건 통과 |
| 훅 루트 재현(임시 중첩 worktree) | 수정 전 worktree Stop 0 → 수정 후 2. 메인 0, `CLAUDE_PROJECT_DIR` 경로 2, PostToolUse 문법 오류 차단. 두 사본 `cmp` 동일 |
| `SubcontractorFlowTest`(erection-whatif worktree) | 3건 통과 |
| 기본 스모크 / what-if 스모크 | 통과 / 통과, 남은 프로세스 없음 |
| 새 세션에서 명령 7개(`/siws-check`, `/siws-audit`, 공용 4개, `/siws-handoff`) | 공유 폴더에서 모두 펼쳐짐. worktree에서는 공용 명령 `NO-COMMAND`(P1-1) |
| `tools/verify erp portal` | ERP 91건 실행, 1건 건너뜀(PostgreSQL 전용), 나머지 통과. 포털 문법 통과 |
| `tools/verify design` | 기존 포털 홈 내비게이션 불일치 1건만(기준 `638a2b4`와 동일) |
| `git diff --check`, 미추적 파일 공백 검사 | 통과 |

### 남은 확인

- **공용 스킬 커밋·병합 여부:** P1-1을 풀려면 사용자가 정해야 한다.
- **Codex 실제 동작:** 아래 후속 확인 참고. 훅 신뢰와 패치 입력 처리 확인이 남아 있다.
- **Claude 명령별 `model:` 설정:** 넣을지는 위 권장표를 보고 결정한다.
- 커밋·원격 푸시·배포는 하지 않았다.

### Codex 후속 확인

- 새 Codex 로컬 서버에서 `skills/list`는 공용 스킬 4개를 찾았다. `hooks/list`에는 `PostToolUse`의 `Edit|Write`와 `Stop`이 모두 등록되어 있으며 두 항목 모두 `untrusted`였다. 사용자가 훅 정의를 검토해 신뢰하기 전까지 실제 편집 이벤트 실행은 미확인이다.
- [Codex 훅 명세](https://learn.chatgpt.com/docs/hooks)에서 입력에 `cwd`가 포함되고 `apply_patch`가 `Edit|Write`에 매칭되는 것을 확인했다.
- 같은 문법 오류 파일을 임시 Git 저장소에 두고 두 이벤트 형식을 검사기에 전달했다. `file_path`를 가진 Claude 입력은 오류를 잡아 종료 코드 2, `command`를 가진 Codex 입력은 검사 없이 종료 코드 0이었다. worktree 루트 판별과는 별도로 Codex 패치 입력에서 수정 경로를 추출하는 처리가 필요하다.
- `.claude/hooks/check.py`와 `.codex/hooks/check.py`는 동일한 내용을 확인했다. 이 점검에서는 훅 설정·신뢰 상태와 스크립트는 그대로 두고 결과만 기록했다.
