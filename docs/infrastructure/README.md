# SIWS 인프라 현황

> **2026-11-30 구성 변경.** 이 문서는 모든 서비스가 Mac 한 대에 있던 2026-11-28의 조사 기록이다. 지금은 PostgreSQL·InfluxDB·Ollama가 Tailscale로 연결된 서버 PC에, ERP·Portal·도우미·Unity와 Redis(`tools/dev redis`)가 Mac에 있고, ERP는 DB 연결 풀을 쓴다. 현재 구성은 [데이터·추론 서버 분리](../development.md#데이터추론-서버-분리)와 [인프라](../apps/infrastructure.md), 측정은 [성능 측정](../benchmarks.md)을 기준으로 한다. 아래의 포트·프로세스 표는 당시 실측이다.

2026-11-28 16:53 KST부터 Mac에서 읽기 전용으로 조사했다. 기준 작업 폴더는 저장소 루트, 브랜치는 `integration/monorepo`, HEAD는 `3de488d`다. 조사 시 작업 트리에 기존 변경이 있었다. 이 문서의 소스 근거는 관측 당시 파일이며, 이미 떠 있는 Python 프로세스에 해당 파일의 최신 변경이 모두 로드됐는지는 별도 확인이 필요하다.

| 읽을 문서 | 내용 |
| --- | --- |
| [구조와 요청 흐름](architecture.md) | 1–4. 전체 다이어그램, 실제 포트·프로토콜·실행 명령, Cloudflare와 Nginx의 관계 |
| [데이터와 설정](data-and-config.md) | 5, 8, 10. PostgreSQL·Redis·InfluxDB, 설정 및 변수, worktree 격리 |
| [운영과 장애 점검](operations.md) | 6–7. 시작·종료·재시작, 장애 단계별 진단과 로그 위치 |
| [보안 검토](security.md) | 9. 확인한 보호 장치, 남은 위험과 개선 우선순위 |

## 현재 상태

| 확인 대상 | 직접 확인한 결과 |
| --- | --- |
| ERP, Portal, Assistant, Ollama, InfluxDB | 각각 `8001/api/meta`, `8080/config`, `8787/assistant/health`, `11434/api/version`, `8086/health`가 200. Assistant는 `ready: true`, 모델은 `qwen3:4b`. |
| PostgreSQL·Redis·InfluxDB | Docker 컨테이너 세 개 모두 healthy. PostgreSQL에서 `shipyard` DB 조회 성공. |
| Tailscale | Serve가 443 → 18081, 8443 → 18082를 제공. 이 Mac에서 두 홈과 8443의 챗봇 상태 조회가 200. 외부 사용자별 ACL은 따로 검사하지 않았다. |
| Cloudflare | `cloudflared` 프로세스 세 개가 실행 중. 기존 공개·보호 주소는 DNS 해석 실패로 HTTP 응답까지 도달하지 못했다. 해당 로그에는 `Unauthorized: Tunnel not found`가 있다. |
| Cloudflare 내부 역방향 프록시 | 정확한 Host를 보내면 `18089/erp/` 303, `18091/` 200, 구형 `18083/` 200. 이 응답은 localhost에서 확인한 것이며 외부 연결 성공을 의미하지 않는다. |

**표기 기준** · **실측**은 프로세스, 포트, 응답, Docker 메타데이터에서 확인한 사항이다. **소스**는 저장소 파일의 구현과 기본값이다. **해석**은 정황을 설명한 것이며, **미확인**은 실제 사용자 로그인·관리자 작업·Cloudflare 정책처럼 검증하지 못한 범위다. 인증 값, 이메일, 외부 접속 주소는 문서에 넣지 않았다. 위 검증은 요청 전송과 읽기 전용 조회로 진행했고 서버를 시작·종료·재시작하지 않았다.
