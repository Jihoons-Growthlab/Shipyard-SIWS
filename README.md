# SIWS · 조선소 생산관리 ERP와 디지털 트윈

**Shipyard Integrated Work System.** 디지털 트윈에 필요한 데이터를 얻기 위해 자재 소요(MRP) 기반 생산관리 ERP를 직접 만들고, 그 데이터로 Unity 3D 조선소를 재생하는 개인 프로젝트입니다. 포털 하나에서 ERP, 생산 관제, 장비 모니터링, 야드 셔틀 길찾기, 디지털 트윈, 로컬 LLM 도우미를 사용합니다.

![Unity 디지털 트윈에서 시점을 돌려 야드를 둘러보고, 도크를 눌러 점유 현황을 여는 화면](docs/media/twin/yard.gif)

`Python` · `PostgreSQL` · `Redis` · `InfluxDB` · `Unity 6 (C#, URP, UI Toolkit, WebGL)` · `FastAPI` · `MCP` · `Ollama` · `Docker` · `Tailscale` · `Nginx` · `Cloudflare Tunnel` · `Claude Code` · `Codex`

| 앱 | 상세 페이지 |
| --- | --- |
| 포털 | [로그인, 운영 홈, 생산 관제, 장비 모니터링, 야드 셔틀 길찾기](docs/apps/portal.md) |
| 생산관리 ERP | [계획(대·중·소일정, BOM, MRP)과 실행(작업지시, 블록 이동, 품질)](docs/apps/erp.md) |
| Unity 디지털 트윈 | [야드 탐색, 블록 탑재 재생, 3인칭 걷기, 통합검색](docs/apps/twin.md) |
| 조선소 도우미 | [로컬 LLM과 MCP 조회 도구](docs/apps/assistant.md) |
| 인프라 | [서버 분리, 접속 경로와 보안, 운영](docs/apps/infrastructure.md) |

## 왜 만들었나

디지털 트윈 업무를 하면서 **직접 처음부터 구축해 보고 싶었습니다.** 막상 시작하니 가장 큰 문제는 3D가 아니라 **데이터가 없다는 것**이었습니다. 크레인이 어떤 블록을 언제 들어 올리는지, 블록이 어디에 쌓여 있다가 어느 도크로 가는지 알려 줄 원천이 없었습니다.

그래서 생산관리 ERP를 다뤄 본 경험을 살려, 트윈보다 먼저 **자재 소요 기반 ERP**를 만들었습니다. 설계 BOM에서 제조 BOM과 자재 소요를 계산하고, 작업지시·블록 이동·탑재 계획까지 이어지는 업무 데이터가 트윈이 그리는 모든 움직임의 원천이 됩니다. 조선소 공정은 AI에게 계속 질문하며 배웠고, 배운 내용을 ERP의 업무 규칙과 검사로 옮겼습니다.

![기준정보에서 BOM, MRP, 작업지시, 블록 이동, 탑재 계획까지의 ERP 데이터가 API와 스냅샷으로 Unity 트윈에 전달됩니다](docs/media/readme/erp-to-twin.svg)

## 시스템 구성

![브라우저는 포털 하나로 들어오고, 앱은 개발 Mac에서, PostgreSQL·Redis·InfluxDB·Ollama는 Tailscale로 연결된 Windows 서버에서 실행합니다](docs/media/readme/architecture.svg)

| 구성 | 역할 |
| --- | --- |
| **Portal** (8080) | 모든 접속의 입구입니다. 화면을 제공하고 ERP·도우미 요청을 중계하며, Unity WebGL 빌드를 `/twin/`에서 제공합니다. 장비 모의 계측 수집기도 여기서 돕니다. |
| **생산관리 ERP** (8001) | 업무 API와 권한 검사, 계획 계산을 맡습니다. 외부 웹 프레임워크 없이 Python 표준 라이브러리 HTTP 서버로 구현했고, 의존성은 `psycopg`와 `redis` 두 개입니다. |
| **Unity 디지털 트윈** | Unity 6로 만든 3D 조선소입니다. 같은 코드에서 macOS 앱과 WebGL을 빌드합니다. ERP에 연결하면 계획을 읽고, 연결할 수 없으면 빌드에 포함한 스냅샷으로 실행합니다. |
| **조선소 도우미** (8787) | FastAPI와 FastMCP로 만든 조회 도우미입니다. 사용자 권한으로 ERP를 조회하고 로컬 모델이 답합니다. |
| **데이터·추론 서버** | PostgreSQL, Redis, InfluxDB, Ollama를 Windows 노트북에서 실행합니다. 서비스 포트는 Tailscale 주소에만 엽니다. |

| 규모 (2026-11-30) | 값 |
| --- | --- |
| 코드 | ERP Python 1.08만 줄 · Unity C# 2.41만 줄 · 트윈 파이프라인 Python 3.8천 줄 · 포털·도우미 JS 3.4천 줄 (테스트 제외) |
| 테스트 | ERP 90개 · Unity EditMode 122개 · 도우미 12개 · 셔틀 운행 기준 벡터(Python·JS·C# 공통) |
| 데이터 | 테이블 102개 · 행 약 4.8만 개 · 호선 17척 · 블록 1,027개 · 탑재 계획 975건 · 블록 이동 2,104건 |
| 배포 | WebGL 압축 41.9MB · 장비 계측 1초 주기 수집, 7일 보관 |

세 앱을 한 저장소(모노레포)에 둔 이유는 두 가지입니다. ERP는 실제 업무용이 아니라 **디지털 트윈에 데이터를 공급하기 위한 시스템**이라, 호선·블록·시설·장비 ID와 좌표·시각 규칙이 트윈과 함께 바뀌어야 합니다. 또 개인 컴퓨터 자원이 한정돼 있어 여러 저장소와 실행 환경을 따로 관리하기 어려웠습니다. 앱 사이의 규칙은 [연동 기준](shared/contracts/README.md) 한 곳에 둡니다.

## 데이터 목적에 맞춘 저장소

![업무 원본은 PostgreSQL, 세션과 캐시는 Redis, 장비 계측은 InfluxDB, 자연어 응답은 로컬 Ollama가 맡고, 읽기는 ERP API 한 경로로 모입니다](docs/media/readme/data-stores.svg)

모든 데이터를 PostgreSQL에 넣지 않고 성격에 따라 나눴습니다. 호선·블록·BOM처럼 관계와 트랜잭션이 필요한 업무 원본은 PostgreSQL에, 만료되어도 다시 만들 수 있는 로그인 세션은 Redis에, 1초마다 쌓이고 7일 뒤 버리는 장비 계측은 InfluxDB에 둡니다. 포털·트윈·도우미는 DB에 직접 붙지 않고 ERP API로 읽어서, 권한과 업무 규칙이 ERP 한 곳에 모입니다.

## 로컬 LLM과 MCP

![질문이 포털을 거쳐 도우미 서버로 가고, MCP 조회 도구가 사용자 권한으로 ERP를 읽은 뒤 Windows GPU의 로컬 모델이 근거와 함께 답합니다](docs/media/readme/assistant.svg)

도우미는 클라우드 API 대신 **Ollama의 4B 로컬 모델**을 씁니다. 조회 결과를 설명하는 에이전트에는 이 정도 모델로 충분했고, API 비용이 없으며 모델 추론을 자체 서버에서 처리합니다. MCP 서버도 직접 구현해서 같은 조회 도구를 Claude Code 같은 외부 MCP 클라이언트에서도 쓸 수 있습니다. [도우미 상세](docs/apps/assistant.md)

| 측정 (질문 3종 × 2회) | p50 | 범위 |
| --- | ---: | --- |
| 문장 질문: ERP 조회 + 모델 답변 | 9.4초 | 2.1~14.3초 |
| 버튼 조회: 조회 도구만, 모델 없음 | 0.29초 | 최대 0.35초 |
| 모델 생성 속도 (256토큰, GTX 1060) | 33.2 토큰/초 | 5회 |

응답 시간의 대부분은 모델 생성입니다. 그래서 자주 쓰는 조회는 모델을 거치지 않는 버튼으로도 제공합니다.

## 개선해 온 과정

### 1. AI 에이전트를 팀원처럼 쓰는 하네스

![컨텍스트, 병렬 구현, 자동 검사, 교차 리뷰, 인수인계의 다섯 단계와 보안 가드레일](docs/media/readme/ai-harness.svg)

Claude Code와 Codex로 개발하면서 처음에는 매번 같은 설명을 반복하고, 한 에이전트가 고친 것을 다른 에이전트가 덮어쓰는 일이 있었습니다. 그래서 규칙은 문서로, 검사는 자동으로, 리뷰는 다른 에이전트가 하도록 바꿨습니다.

- **컨텍스트:** `AGENTS.md`와 앱별 `CLAUDE.md`에 어디부터 읽을지, 무엇을 지킬지 적었습니다. 앱 사이 규칙은 [연동 기준](shared/contracts/README.md), Unity 수정 위치는 [작업별 경로](apps/twin/docs/project-map.md)에 둡니다.
- **자동 검사:** Claude Code 훅이 파일을 고칠 때마다 Python·JSON·셸 문법을, 작업을 마칠 때 `git diff --check`를 검사합니다. 앱별 테스트는 `tools/verify erp portal twin design` 한 명령으로 돌립니다.
- **교차 리뷰:** 한 에이전트의 변경분을 다른 에이전트가 다시 읽고, 고치기 전 코드에서 실패가 재현되는지까지 확인합니다. 예를 들어 크레인 정격하중표 작업은 Codex 리뷰 → Claude 수정 → 수정 전 코드로 3건 실패 재현 → 수정 후 3/3 통과 → Codex 독립 재검증 순으로 진행했습니다. [리뷰 기록](docs/handoffs/herdr-review.md)
- **보안 가드레일:** 에이전트는 샌드박스에서 실행되고 `.env`와 `~/.ssh` 읽기가 막혀 있습니다. 비밀번호·토큰과 로컬 DB는 `.gitignore`로 Git에서 빼고, 문서에는 IP·이메일 같은 개인 접속 정보를 쓰지 않습니다. 테스트는 실제 DB 대신 임시 SQLite로 돌립니다.

[AI 작업·리뷰 절차](docs/ai-workflow.md)

### 2. 접속 경로마다 다른 게이트

![로컬, Tailscale, 인터넷 시연 세 경로가 각자의 게이트를 거쳐 포털에 도착하고, 업무 권한은 ERP가 최종 확인합니다](docs/media/readme/network.svg)

지인에게 시연하려고 외부 접속을 열면서 경로별로 막는 방법을 나눴습니다. Tailscale 기기는 Nginx가 본인 식별과 시연 허용 목록을 확인하고, 인터넷 시연은 로그인 게이트가 Host·Origin을 검사하고 로그인 시도를 분당 12회로 제한합니다. 어떤 경로로 들어와도 업무 권한은 ERP가 요청마다 확인합니다. [인프라 상세](docs/apps/infrastructure.md)

### 3. 디스크 부족 → 데이터·추론 서버 분리

![Mac 한 대에서 모든 서비스를 돌리던 구조에서 데이터와 추론을 Windows 서버로 옮겨, 여유 공간이 31GB에서 53GB가 되었습니다](docs/media/readme/server-split.svg)

Mac 디스크가 31GB까지 줄자, 상태를 가진 서비스(PostgreSQL, Redis, InfluxDB, Ollama)만 쓰지 않던 Windows 노트북으로 옮겼습니다. 자주 고치는 앱 서버와 Unity는 Mac에 남겼습니다.

- **정리:** 프로젝트가 쓰지 않는 Unity 에디터(17GB)와 지난 데모 빌드(5.7GB)를 지워 여유 공간을 **31GB → 53GB**로 늘렸습니다. Mac의 Docker 이미지(정리 가능 11.3GB)와 빌드 캐시(4.5GB), 모델(3.2GB)은 서버가 안정적인지 확인한 뒤 정리합니다.
- **설정 분리:** 코드에 고정돼 있던 DB·InfluxDB 주소를 환경변수로 바꿨습니다. 설정하지 않으면 예전처럼 로컬을 쓰고, 명령 앞에 주소를 주면 `.env`보다 우선해서 로컬과 원격을 같은 코드로 비교할 수 있습니다.
- **이전 점검:** 앱을 멈춘 뒤 DB를 옮기고, 양쪽 102개 테이블의 행 수 해시가 같은지 확인했습니다. 행 수는 누락을 찾는 첫 단계이고, 실제 전환은 ERP 로그인과 조회로 확인했습니다.

옮긴 뒤 같은 데이터로 로컬과 원격을 측정해 보니, 디스크를 얻은 대신 치른 비용이 숫자로 드러났습니다.

| 측정 | 로컬 (Mac Docker) | 원격 (Windows, Tailscale) |
| --- | ---: | ---: |
| DB 왕복 `SELECT 1` p50 / p95 (200회) | 0.17ms / 0.44ms | 20ms / 160ms |
| 탑재 일정 계산이 보내는 SQL | 1,520번 | 1,520번 |
| 탑재 일정 API 첫 호출 (캐시 없음) | 0.55초 | **43.6초** (아래 4에서 1.42초로 개선) |
| ERP API 반복 호출 p50 (캐시 있음, 12종) | 1~5ms | 120~320ms |
| 모델 생성 속도 (256토큰) | 33.8 토큰/초 (M4) | 33.2 토큰/초 (GTX 1060) |

- **요청당 고정 비용:** 캐시가 있어도 요청마다 세션 확인과 캐시 조회가 Windows를 오가서 약 120ms가 더 듭니다.
- **모델 이전의 실제 효과:** 생성 속도는 M4와 같습니다. 얻은 것은 속도가 아니라 Mac의 디스크와 메모리(실행 중 약 3.2GB)입니다.

### 4. 측정으로 찾은 N+1 쿼리 제거

가장 크게 느려진 탑재 일정 API를 따라가 보니, 계획 975건을 처리하면서 블록마다 탑재 실적과 도크 예약을 따로 조회해 SQL을 1,520번 보내고 있었습니다. 같은 기기에서는 왕복이 0.17ms라 0.5초에 끝나 보이지 않던 구조가, 왕복이 100배 넘게 비싸지자 그대로 드러났습니다.

탑재 실적과 도크 예약을 처음에 한 번씩만 읽고 메모리에서 찾도록 바꿨습니다(`apps/erp/resources.py`의 `erected_days`, `booking_check`).

| 탑재 일정 (원격 DB) | 고치기 전 | 고친 뒤 |
| --- | ---: | ---: |
| 보내는 SQL | 1,520번 | **9번** |
| 계산 시간 (중앙값, 전 3회·후 5회) | 42초 | **0.45초** |
| API 첫 호출 (캐시 없음) | 43.6초 | **1.42초** |

- **결과가 같은지:** 실제 데이터 975건의 계산 결과를 고치기 전후로 저장해 비교했고, 바이트 단위로 같았습니다.
- **다시 생기지 않게:** 블록을 5개 더 넣어도 SQL 수가 그대로인지 보는 테스트를 넣었습니다. 고치기 전 코드에서는 11번 → 16번으로 늘어 이 테스트가 실패하는 것을 확인했습니다.

남은 개선은 ① 작고 잃어도 되는 Redis를 다시 Mac에 두어 요청당 약 120ms 줄이기, ② 서버 PC 유선 연결로 p95 변동 확인입니다. 측정 환경과 다시 재는 방법은 [성능 측정](docs/benchmarks.md)에 있습니다.

[서버 분리 절차](docs/development.md#데이터추론-서버-분리) · [개발 기록](docs/changelog.md)

## 실행

[로컬 개발 가이드](docs/development.md)에서 최초 설치와 환경변수를 설정한 뒤, 저장소 루트에서 각 서비스를 실행합니다.

| 서비스 | 명령 | 접속 |
| --- | --- | --- |
| PostgreSQL · Redis | `tools/dev db-up` (또는 [서버 PC](docs/development.md#데이터추론-서버-분리)) | 55432 · 56379 |
| InfluxDB | `tools/dev equipment-db-up` | 8086 |
| ERP | `tools/dev erp` | [ERP](http://127.0.0.1:8001/) · [Swagger](http://127.0.0.1:8001/docs) |
| Portal | `tools/dev portal` | [Portal](http://127.0.0.1:8080/) |
| 조선소 도우미 | `tools/dev assistant` | 포털·ERP·트윈 오른쪽 아래 |
| Unity WebGL | `apps/twin/tools/build-web.sh` | [포털 디지털 트윈](http://127.0.0.1:8080/twin/) |
| Unity macOS 앱 | `tools/dev twin-build` 후 `tools/dev twin-run` | 에디터 6000.3.23f1 |

검사는 `tools/verify erp portal twin design`으로 실행합니다.

## 문서

| 문서 | 내용 |
| --- | --- |
| [기능 명세](docs/spec.md) | ERP 메뉴별 업무 규칙, Unity 화면 조작 |
| [ERP–Twin 연동 기준](shared/contracts/README.md) · [스냅샷 형식](apps/twin/docs/TWIN_FORMAT.md) | ID·좌표·시각 규칙, 오프라인 데이터 |
| [ERP 업무 흐름](apps/erp/docs/ERP_WORKFLOW.md) · [ERP API](apps/erp/README.md) | 업무 순서, API 사용법 |
| [Unity 실행](apps/twin/README.md) · [Unity 코드 구조](apps/twin/docs/project-map.md) | 데이터 갱신, 작업별 수정 위치 |
| [공간 데이터·길찾기·셔틀](docs/spatial-routing.md) | 도로망, 경로 계산, 셔틀 운행 모의 |
| [인프라 현황](docs/infrastructure/README.md) | 실측 포트·프로세스, 장애 점검, 보안 검토 |
| [성능 측정](docs/benchmarks.md) | 측정 환경, 로컬·원격 비교, 다시 재는 명령 |
| [개발 기록](docs/changelog.md) | 날짜별 변경과 검증 범위 |
