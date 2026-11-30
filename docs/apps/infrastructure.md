# 인프라

[프로젝트 개요](../../README.md) · [포털](portal.md) · [ERP](erp.md) · [디지털 트윈](twin.md) · [도우미](assistant.md)

SIWS는 개인 장비 두 대에서 돌아간다. ERP·Portal·도우미 API와 Unity는 개발 Mac에서 실행한다. PostgreSQL·Redis·InfluxDB와 Ollama는 Windows 노트북에서 실행하고, 둘은 Tailscale 사설망으로 연결한다. 외부 시연은 Tailscale과 Cloudflare 터널로 열고, 경로마다 다른 게이트를 둔다.

![브라우저는 포털 하나로 들어오고, 앱은 개발 Mac에서, PostgreSQL·Redis·InfluxDB·Ollama는 Windows 서버에서 실행한다](../media/readme/architecture.svg)

## 서버 분리

![Mac 한 대에서 모든 서비스를 돌리던 구조에서 데이터와 추론을 Windows 서버로 옮겨 여유 공간이 31GB에서 53GB로 늘어난 기록](../media/readme/server-split.svg)

| 단계 | 한 일 | 확인한 것 |
| --- | --- | --- |
| 원인 파악 | 디스크 사용량을 재서 Unity 에디터 2개(34GB), Docker(14GB), 데모 빌드(5.7GB), Ollama 모델(3.2GB)을 찾음 | 프로젝트는 에디터 6000.3.23f1만 사용 |
| 즉시 정리 | 안 쓰는 에디터와 데모 빌드 삭제 | 여유 공간 31GB → 53GB |
| 역할 분리 | PostgreSQL·InfluxDB와 모델 추론은 Windows에, 앱 서버·Unity·Redis(세션·캐시)는 Mac에 배치 | 측정 후 Redis만 Mac으로 되돌림 |
| 설정 분리 | 고정돼 있던 DB·InfluxDB 주소를 환경변수로 | 설정이 없으면 로컬을 써서 기존 동작 유지, ERP 테스트 90개 통과 |
| 데이터 이전 | 앱을 멈춘 뒤 Mac 컨테이너에서 Windows로 바로 복원 | 이전 당시 102개 테이블의 테이블별 행 수 해시가 일치 |
| GPU 추론 | NVIDIA 드라이버 527.56 → 582.78 | Vulkan에서 CUDA로 전환, 256토큰 생성 33.2토큰/초 (Mac M4 33.8토큰/초와 비슷) |
| 운영 대비 | 재부팅 후 컨테이너 자동 시작 작업, 절전 끄기, 되돌리기 절차 문서화 | 서비스별 주소를 로컬 기본값으로 복구 가능 |

같은 데이터로 다시 잰 원격 DB 왕복은 p50 20ms, p95 160ms다(로컬 0.17ms). 이 비용 때문에 N+1 쿼리 4곳(블록 준비 현황은 SQL 16,251번), 요청마다 새로 여는 DB 연결(약 165ms), 원격 세션·캐시(요청당 약 120ms)가 드러났다. 일괄 조회, 연결 풀, Redis를 Mac으로 되돌리는 것으로 고쳐 캐시된 요청은 2~3ms, 가장 무거운 블록 준비 현황 첫 호출은 1.45초가 됐다. [성능 측정](../benchmarks.md)

테이블별 행 수 일치는 복원 후 누락 여부를 점검하는 첫 단계다. 값이 바뀌어도 행 수는 같을 수 있으므로 실제 전환을 검증하려면 핵심 레코드 값과 ERP 로그인·조회도 확인해야 한다. 전환 뒤 원격 DB에 새 쓰기가 들어갔다면 주소만 되돌릴 경우 오래된 원본에 접속하게 된다. 최신 원격 데이터를 로컬에 복원한 후 주소를 바꾸는 순서가 필요하다. [PostgreSQL 백업·복원 문서](https://www.postgresql.org/docs/17/app-pgdump.html)

Mac은 ERP 조회를 처리하는 동안 Windows의 PostgreSQL에 의존한다. Windows 절전이나 Tailscale 연결 단절은 앱 서버가 살아 있어도 업무 조회에 영향을 준다. 실행 절차는 [개발 가이드](../development.md#데이터추론-서버-분리)에, 서버 PC용 Compose 파일은 [`ops/remote-server/compose.yaml`](../../ops/remote-server/compose.yaml)에 있다.

## 접속 경로와 보안

![로컬, Tailscale, 인터넷 시연 세 경로가 각자의 게이트를 거쳐 포털에 도착하고, 업무 권한은 ERP가 최종 확인합니다](../media/readme/network.svg)

| 경로 | 게이트 |
| --- | --- |
| Mac 브라우저 | 루프백(127.0.0.1)으로 포털에 직접 연결 |
| Tailscale 기기 | Tailscale Serve가 HTTPS를 맡고, Nginx가 본인 식별 헤더(본인용) 또는 허용 목록(시연용)을 확인 |
| 인터넷 시연 | Cloudflare 터널 → 로그인 게이트(`ops/public-demo/live.py`): Host·Origin 검사, 본문 64KiB 제한, 로그인 IP당 분당 12회 |
| 데이터 서버 | 서비스 포트를 tailnet 주소에만 바인딩하고, Windows 방화벽은 Tailscale 대역(100.64.0.0/10)만 허용 |

어떤 경로든 마지막에는 ERP가 토큰과 그룹·메뉴 권한을 요청마다 확인한다. 남은 위험과 개선 순서는 [보안 검토](../infrastructure/security.md)에 정리한다.

## 개발 하네스

![컨텍스트, 병렬 구현, 자동 검사, 교차 리뷰, 인수인계의 다섯 단계와 보안 가드레일](../media/readme/ai-harness.svg)

| 장치 | 위치 | 하는 일 |
| --- | --- | --- |
| 에이전트 지침 | `AGENTS.md`, `CLAUDE.md`, 앱별 `AGENTS.md` | 요청에 해당하는 앱만 읽고, 연동·디자인 규칙 문서를 먼저 확인 |
| 권한 차단 | `.claude/settings.json` | `.env`, `secrets/`, `~/.ssh`, `~/.aws` 읽기 차단, 샌드박스 실행 |
| 편집 훅 | `.claude/hooks/check.py` | 편집할 때 Python·JSON·셸 문법 검사, 작업 종료 시 `git diff --check` |
| 검증 명령 | `tools/verify`, `/siws-check` | 앱별 테스트와 디자인 토큰 동기화 검사 |
| 교차 리뷰·인수인계 | [AI 작업 절차](../ai-workflow.md), `docs/handoffs/` | 다른 에이전트의 재검증, 미검증 항목을 남기는 기록 |
| 비밀 관리 | `.gitignore`, `.env.example` | 비밀번호·토큰·로컬 DB·덤프를 Git에서 제외 |

## 관련 문서

- [인프라 현황](../infrastructure/README.md): 실측 포트·프로세스, 요청 흐름, 장애 점검 순서
- [데이터와 설정](../infrastructure/data-and-config.md) · [운영과 장애 점검](../infrastructure/operations.md)
- [README 그림 생성 스크립트](../../tools/readme_diagrams.py): 구조 그림을 코드로 고치고 다시 생성
