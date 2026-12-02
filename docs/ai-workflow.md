# SIWS 작업·리뷰·인수인계

## 작업 시작

요청의 완료 조건, 담당 앱, 작업 브랜치 또는 기준 커밋부터 확인한다. 이미 수정된 파일이 있으면 작성자와 담당 범위를 확인하고 기존 변경을 보존한다. Claude와 Codex가 동시에 구현할 때는 작업별 브랜치와 worktree를 사용한다. 기존 공유 작업 폴더에 여러 작업이 섞여 있으면 이관 전에 작업별 범위를 확인한다.

진입 지침은 루트와 앱의 AGENTS.md·CLAUDE.md를 사용한다. 포트와 실행 명령은 [개발 가이드](development.md), API·업무 기준은 [ERP–Twin 연동 기준](../shared/contracts/README.md), Unity 수정 위치는 [작업별 경로](../apps/twin/docs/project-map.md)를 기준으로 삼는다. 요청과 관련된 범위부터 읽는다.

## 컨텍스트와 세션

- 첫 단계에서는 사용자 요청, 해당 앱의 진입 지침, `git status --short`와 관련 경로의 diff를 확인한다. 다음에는 작업별 경로에서 해당 절과 호출부만 연다. 전체 빌드 로그가 필요하면 파일 경로를 기록하고 본문에는 첫 오류와 요약만 가져온다.
- 같은 목표·worktree의 검증과 후속 수정은 기존 세션에서 이어간다. 앱·배포 대상이나 목표가 바뀌면 새 세션에 기준 커밋, 관련 파일, 검증 결과와 다음 한 가지 작업만 전달한다. 한도가 낮으면 편집과 검증을 마치는 단계마다 작업 기록을 갱신한다.
- 반복 업무는 관련 Skill 또는 명령을 그때 불러온다. 훅으로는 빠르고 결정적인 검사만 실행한다. MCP는 로컬 소스·명령으로 해결할 수 없는 데이터 또는 작업에만 사용한다. 운영 챗봇 MCP는 개발 도구의 기본 의존성이 아니다.

## 구현과 교차 리뷰

Codex와 Claude 어느 쪽에서든 [Herdr 교차 리뷰](herdr-review.md)로 상대에게 검토를 요청할 수 있다.

SIWS의 기본 역할은 Codex가 앱 간 연결·데이터 연동·통합 검증을, Claude가 섬세한 화면과 상호작용 구현을 맡는 것이다. 작업별로 담당 파일을 먼저 나눈다.

1. 구현 담당이 변경분과 검증 결과를 넘긴다. 작업 브랜치와 기준 커밋, 의도한 변경 범위를 포함한다.
2. 리뷰 담당은 변경분을 먼저 읽은 뒤 필요한 호출부, API 계약과 테스트를 확인한다. 재현 가능한 문제만 파일·줄, 사용자 영향, 검증 방법과 함께 남긴다. ERP 연동 변경은 권한, 계획과 실적의 구분, 호선·블록·시설 ID, 좌표와 시각, Portal·Twin 소비 코드까지 확인한다.
3. 구현 담당이 수정하고 관련 테스트를 다시 실행한다. 완료 기록에는 발견한 사항과 수정 결과, 남은 검증을 남긴다. 배포나 서버 재시작이 요청 범위에 포함되면 그 결과도 기록한다.

## 공통 검증

저장소 루트에서 변경 범위에 해당하는 [검증 명령](../tools/verify)을 실행한다. 여러 범위를 한 번에 지정할 수 있다. 예시는 `tools/verify erp portal`이다.

| 범위 | 명령과 확인 내용 |
| --- | --- |
| ERP | `tools/verify erp`. 임시 SQLite와 메모리 캐시로 ERP 테스트 전체 실행. PostgreSQL·Redis 동작 변경 시 전용 테스트 인스턴스에서 별도 확인한다. |
| Portal | `tools/verify portal`. Python 문법 확인. 화면 변경은 해당 페이지에서 동작을 확인한다. |
| Unity | `tools/verify twin`. EditMode 테스트. 조작이나 화면 배치 변경은 실제 플레이 화면에서 확인하고, 웹 배포 시 WebGL 빌드와 브라우저 로딩을 확인한다. |
| Design | `tools/verify design`. 토큰 문서·`shared/design/siws.css`·Unity 테마 미러 동기화, 페이지의 공통 헤더 재정의와 미정의 토큰 사용 검사. |
| Nginx | `tools/verify nginx`. 실행 중인 Portal을 대상으로 임시 로컬 포트에서 미리보기. 실제 HTTPS를 변경했다면 본인용·친구용 접근 범위도 확인한다. |

## 다음 세션에 넘길 작업 기록

작업별 PR을 사용하면 PR 본문에 기록한다. PR 없이 이어가는 작업은 `docs/handoffs/<작업명>.md` 한 곳에 남기고 다음 담당자에게 경로를 전달한다. 완료된 결정은 관련 명세에 반영한다. 비밀, 개인 접속 정보, 전체 대화 원문은 기록에서 제외한다.

```text
목표와 완료 조건
브랜치·기준 커밋·수정 범위
완료한 변경과 결정 근거
리뷰 결과와 수정 상태
실행한 검사와 결과
미확인 항목과 다음 단계
```

- `python3 -B tools/handoffs.py [작업명]`은 현재 저장소에 붙어 있는 Git worktree에서 기록 경로를 찾는다. 같은 파일의 동일한 사본은 한 번만 표시한다. 찾은 파일과 그 worktree의 변경분을 함께 읽는다.
- 구현과 리뷰는 같은 작업 기록에 남긴다. 각 세션이 종료할 때 마지막으로 확인한 결과와 다음 담당자가 실행할 명령을 갱신한다.
- 같은 컴퓨터에서는 미커밋 기록도 해당 worktree에서 읽을 수 있다. 다른 컴퓨터로 넘길 때는 합의한 브랜치에 기록을 커밋하고 공유하거나 PR에 남긴다.

## 공용 스킬

Codex는 `.agents/skills/`의 스킬을 사용하고, Claude는 아래 명령으로 같은 `SKILL.md`를 읽는다. 명령이 없는 `siws-erp-read-api`, `siws-portal-ui`, `siws-twin-change`는 해당 작업 전에 `SKILL.md`를 직접 읽는다. 공용 스킬은 커밋되기 전까지 이 체크아웃에만 있어, 다른 worktree에서 시작한 세션은 찾지 못한다.

| 작업 | 공용 스킬 | Claude 명령 |
| --- | --- | --- |
| 푸시 문서·보안 검사 | [siws-pre-push](../.agents/skills/siws-pre-push/SKILL.md) | `/siws-pre-push` |
| 로그인·권한 검토 | [siws-auth-review](../.agents/skills/siws-auth-review/SKILL.md) | `/siws-auth-review` |
| 브라우저 스모크 | [siws-browser-smoke](../.agents/skills/siws-browser-smoke/SKILL.md) | `/siws-browser-smoke` |
| 서비스 점검 | [siws-service-check](../.agents/skills/siws-service-check/SKILL.md) | `/siws-service-check` |
| 작업 기록 조회·갱신 | `python3 -B tools/handoffs.py [작업명]` | `/siws-handoff [작업명]` |

### 모델 선택

기능 이름이 아니라 변경의 영향과 검증 난이도로 고른다. 기본은 Sonnet이다.

| 모델 | 작업 |
| --- | --- |
| Haiku | 작업 기록 찾기, 변경 파일 분류, 이미 실행한 검사 결과 요약 |
| Sonnet | README·개발 기록 갱신, 포털 UI, 브라우저 스모크, 정해진 서비스 진단, 일반 ERP API와 트윈 수정 |
| Opus | 비밀 검사에서 빠지는 커밋 경로, 업체 간 권한 격리, 세션·캐시가 얽힌 권한, ERP–트윈 계약 변경, 재현이 어려운 시뮬레이션 오류. 이 부분만 따로 검토해도 된다 |

공용 `SKILL.md`에는 모델을 적지 않는다. Claude 명령 파일의 `model:` 설정은 설치 버전 2.1.333에서 적용되는 것을 확인했지만, 명령마다 판단 범위가 달라 넣지 않았다. 전역 기본 모델은 바꾸지 않는다.

## 푸시 전 검사

문서 갱신과 기능 검증은 `siws-pre-push` 절차에서 진행한다. `python3 -B tools/pre_push.py --base <원격 기준 ref>`는 그 기준 이후 현재 HEAD까지의 각 커밋(merge 포함)에서 추가·수정된 파일을 검사한다. 비밀 파일 경로, 로컬 DB, 일부 자격 증명 형식을 보고 값은 출력하지 않는다. 뒤 커밋에서 지운 파일도 앞 커밋에 들어 있으면 차단한다. 검사할 기록을 읽지 못하면 종료 코드 2로 실패한다.

Git 훅은 푸시하는 ref마다 범위를 정한다. 기존 브랜치는 대상 원격 끝 이후 커밋을 검사한다. 새 브랜치·태그에서 푸시 URL과 fetch URL이 같은 경우에만 원격 추적 ref의 이력을 제외한다. 새 ref의 푸시 대상이 다르거나 URL을 직접 지정하면 전체 이력을 검사한다. 원격 끝을 아직 가져오지 않았으면 실패하므로 `git fetch` 후 다시 푸시한다. 연결된 worktree에 검사기가 없으면 메인 체크아웃의 `tools/pre_push.py`를 쓰고, 그것도 없으면 푸시를 막는다.

설치는 기존 훅 경로(`git config core.hooksPath`)와 `pre-push` 유무를 확인한 뒤 **복사**로 한다. 아래 명령은 Git 기본 훅 경로에만 적용한다. 사용자 지정 경로를 쓰거나 기존 훅이 있으면 현재 활성 훅에 검사 호출을 병합한다. 심볼릭 링크의 원본이 사라지면 Git이 훅을 건너뛸 수 있다.

```sh
cp tools/git-hooks/pre-push "$(git rev-parse --git-common-dir)/hooks/pre-push" && chmod 755 "$(git rev-parse --git-common-dir)/hooks/pre-push"
```

탐지 한계: 8MiB를 넘는 파일은 경로만 검사한다. 일반 문자열 비밀번호, 커밋 메시지, `prod.env`처럼 `.env`로 시작하지 않는 설정 파일, 형식이 등록되지 않은 토큰은 잡지 못한다. 새 브랜치는 원격 추적 ref를 이미 원격에 있는 기록으로 믿으므로, 원격에서 지운 브랜치의 추적 ref가 남아 있으면 `git fetch --prune`으로 정리한다. 검사기 자체 확인은 `python3 -B tools/test_pre_push.py`(임시 저장소 사이의 실제 푸시 포함), 작업 기록 탐색 확인은 `python3 -B tools/test_handoffs.py`다.
