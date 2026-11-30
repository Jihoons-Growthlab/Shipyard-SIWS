# 1–4. 아키텍처와 외부 요청 흐름

## 1. 전체 다이어그램

Cloudflare 경로의 점선은 구성상 연결이며, 조사 시 외부 DNS와 터널이 정상 동작하지 않았다. 포트 옆 네트워크 범위는 아래 인벤토리를 참조한다.

```mermaid
flowchart LR
    Wan["외부 브라우저"] -->|"HTTPS 443"| CF["Cloudflare 엣지"]
    Tail["Tailscale 브라우저"] -->|"HTTPS 443 또는 8443"| TS["Tailscale Serve"]
    Local["Mac 브라우저"] -->|"HTTP 8080"| Portal
    CF -.->|"Quick Tunnel · 공개"| Pub["cloudflared → live.py 18089"]
    CF -.->|"이메일 인증 → Quick Tunnel"| Full["cloudflared → Nginx 18091"]
    CF -.->|"구형 보호 터널"| Legacy["cloudflared → Nginx 18083"]
    TS -->|"HTTP 18081"| Demo["시연 Nginx 18081"]
    TS -->|"HTTP 18082"| Owner["본인용 Nginx 18082"]
    Legacy --> Demo
    Pub -->|"HTTP"| Portal["Portal 8080 · 화면·WebGL 파일·API 중계"]
    Full --> Portal
    Demo --> Portal
    Owner --> Portal
    Portal -->|"HTTP REST/JSON"| ERP["ERP 8001"]
    Portal -->|"HTTP JSON"| AI["Assistant 8787 · 로컬 MCP 포함"]
    AI -->|"HTTP · ERP 권한 사용"| ERP
    AI -->|"HTTP · 모델 추론"| Ollama["Ollama 11434"]
    ERP -->|"PostgreSQL TCP"| PG["55432 → 5432 · PostgreSQL"]
    ERP -->|"Redis TCP"| Redis["56379 → 6379 · Redis"]
    Portal -->|"HTTP InfluxDB API"| Influx["8086 → 8086 · 장비 모의 관측"]
```

서비스들은 한 Mac을 공유한다. **루프백** `127.0.0.1`은 같은 Mac의 프로그램끼리만 연결하는 주소다. **역방향 프록시**는 브라우저의 요청을 내부 서버에 전달하는 입구다. Docker 포트의 화살표는 Mac 포트를 컨테이너 포트로 매핑한다는 뜻이다. WebGL은 Portal이 파일을 보내면 브라우저에서 실행되므로 자체 웹 서버 프로세스가 따로 없다.

## 2. 서버별 역할, 포트, 프로토콜, 실행 명령

| 구성 | 실측 PID / 포트 및 프로토콜 | 역할 / 시작 명령과 경로 |
| --- | --- | --- |
| ERP | 67534 / 루프백 8001 HTTP | 업무 REST API·인증·계획. 실측 인자는 `-B app.py --port 8001`, cwd는 `apps/erp`. 표준 `tools/dev erp` → `apps/erp/shipyard-postgres app.py --port 8001`. |
| Portal | 15047 / 루프백 및 Tailscale IP 8080 HTTP | 웹 화면·정적 파일·REST 중계·장비 수집. 실측 `python3 apps/portal/portal.py` 계열. 표준 `tools/dev portal tailnet`은 관측과 같은 바인딩 범위를 만든다. |
| Assistant | 15031 / 루프백 8787 HTTP | FastAPI 챗봇, 로컬 Streamable HTTP MCP. 실측 `-m uvicorn server:app --app-dir apps/assistant --host 127.0.0.1 --port 8787 --no-access-log`. 표준 `tools/dev assistant`. |
| Ollama | 65676 / 루프백 11434 HTTP | 로컬 모델 추론. 실측 `/opt/homebrew/bin/ollama serve`. |
| 공개 로그인 게이트웨이 | 47478 / 루프백 18089 HTTP | SIWS 로그인 및 인증 쿠키 검사. 실측 `python3 ops/public-demo/live.py <공개 호스트>`. 신규 운영 명령 `ops/public-demo/tunnel.sh start public`. |
| Cloudflare 보호 Nginx | 45662·45663 / 루프백 18091 HTTP | 이메일 인증 뒤 실제 Portal 중계. 실측 Nginx 마스터는 `/private/tmp/siws-full-cloudflare-ehdfqutu/nginx.conf` 사용. 신규 `ops/public-demo/tunnel.sh start full`은 [설정 템플릿](../../ops/nginx/cloudflare-full.conf.in) 렌더링. |
| 구형 Cloudflare Nginx | 67905·67906 / 루프백 18083 HTTP | 18081 시연 프록시 앞단. 실측 설정 `/private/tmp/siws-protected-demo.9OgpU2/nginx.conf`. 현재 로그의 이전 경로이며 신규 시작 대상에 포함되지 않는다. |
| Tailscale 시연 Nginx | 12996·12998 / 루프백 18081 HTTP | 외부 시연용 화면·API 허용 목록. 실측 `nginx -p <런타임>/ -c <저장소>/ops/nginx/demo.conf -g 'daemon off;'`. |
| Tailscale 본인 Nginx | 31934·31935 / 루프백 18082 HTTP | 본인 식별 헤더 검사. `local.siws.nginx-owner` LaunchAgent. 설정은 `~/Library/Application Support/SIWS/nginx-owner/nginx.conf`, 설치는 `python3 ops/nginx/install-owner.py`. |
| Tailscale Serve | Tailscale 시스템 프로세스 / tailnet HTTPS 443, 8443 | HTTPS 종료와 내부 Nginx 중계. 실측 `tailscale serve status`에서 모두 tailnet only. |
| cloudflared 3개 | 37122 → 18089, 45511 → 18091, 74945 → 18083 | 인터넷 방향 터널 연결. 실측 18089 인자 `tunnel --config /dev/null --no-autoupdate --protocol http2 --url http://127.0.0.1:18089`. 나머지 두 개에 `--allowed-mail` 존재, 전송 옵션 명시 여부만 확인. 루프백 20241·20242·50533은 connector 자체 포트이며 앱 요청 목적지가 아니다. |
| PostgreSQL 17·Redis 8.10.3 | Mac 루프백 55432·56379 TCP | 데이터와 세션·캐시. `tools/dev db-up`, [Compose](../../apps/erp/compose.yaml). |
| InfluxDB 2.7 | Mac 루프백 8086 HTTP | 장비 모의 관측. `tools/dev equipment-db-up`, [Compose](../../apps/portal/compose.yaml). |
| 임시 모의 서버 | 67953 / 루프백 8099 HTTP | 작업용 임시 폴더의 `mock_server.py`와 `mock.json`. `/` 는 404. Portal·Assistant의 관측 설정에서 이 포트를 참조하는 경로는 확인되지 않았다. |

Nginx의 두 PID는 각각 마스터와 워커다. 저장소의 [nginx.conf](../../ops/nginx/nginx.conf)는 18080 테스트용이며 실측 리스너에는 없었다. 명령의 기준은 [tools/dev](../../tools/dev), [기존 Nginx 운영 가이드](../../ops/nginx/README.md)와 [Cloudflare 스크립트](../../ops/public-demo/tunnel.sh)다.

## 3. Cloudflare에서 서비스까지

1. **공개 주소** · 브라우저가 Cloudflare에 HTTPS로 연결한다. 정상 시 엣지는 외부 방향으로 연결된 `cloudflared`를 통해 Mac의 `live.py:18089`에 HTTP 요청을 전달한다. 조사 시 공개 주소 DNS가 해석되지 않아 이 첫 단계에서 실패했다.
2. **로그인** · [live.py](../../ops/public-demo/live.py#L92)의 `route`는 Host를, [post](../../ops/public-demo/live.py#L129)는 Origin·요청 크기·로그인 요청 제한을 검사한다. `/api/login`은 Portal → ERP로 전달한다. 성공 응답의 ERP 토큰은 기존 웹 코드가 받고, 게이트웨이는 화면·WebGL 파일의 검증에도 쓸 Secure·HttpOnly 쿠키를 설정한다. [forward](../../ops/public-demo/live.py#L151)
3. **업무 화면** · 로그인 전에는 홈과 로그인 소스가 열리고, 업무 화면은 홈으로 이동한다. 로그인 뒤에는 게이트웨이가 쿠키의 세션을 `/api/me`로 대조한다. REST 요청은 기존 Authorization 헤더도 ERP까지 전달되며 업무 조회·저장 권한은 ERP가 검사한다. [live.py의 세션 확인](../../ops/public-demo/live.py#L78) · [ERP의 조회](../../apps/erp/app.py#L538) · [ERP의 저장](../../apps/erp/app.py#L669)
4. **경로별 처리** · Portal의 `/api/*`는 ERP, `/assistant/{health,widget.js,chat}`은 Assistant, `/equipment/`와 `/shuttle/`는 화면, `/equipment/{history,observations}/*`는 모의 관측 기능으로 연결된다. Portal은 장비 조회 권한을 ERP에서 확인한다. `/twin/*`는 WebGL 디렉터리의 파일이며, 브라우저에서 트윈이 같은 출처의 ERP 경로를 사용한다. [Portal 라우팅](../../apps/portal/portal.py#L215) · [WebGL 파일 응답](../../apps/portal/portal.py#L58) · [트윈 WebHost](../../apps/twin/unity/Assets/ShipyardTwin/Runtime/Bootstrap/WebHost.cs)
5. **보호 주소** · 정상 시 엣지 이메일 인증 → 별도 `cloudflared` → Nginx 18091 → Portal 순이다. Nginx는 지정 Host와 POST Origin을 확인하고 Portal용 Host/Origin으로 바꾼다. 이메일 인증 이후 SIWS 계정 권한도 적용된다. 구형 18083은 18081로 전달해 시연 허용 목록을 적용한다. 18091의 내부 응답만으로 Cloudflare 이메일 인증 동작을 확인할 수는 없다.

## 4. 세 계층의 역할 구분

| 계층 | 맡은 일 |
| --- | --- |
| Cloudflare + `cloudflared` | 인터넷 HTTPS와 내부 Mac 연결. DNS, 연결 유지 및 선택적 이메일 인증은 이 경계의 기능이다. |
| `live.py` | 공개 주소에서 SIWS 로그인으로 직접 진입하는 경로의 보안 게이트웨이. 이 경로는 Nginx를 통과하지 않는다. |
| Nginx | 보호 Cloudflare 경로와 Tailscale 경로의 게이트웨이. 각 설정마다 허용 정책이 다르다. 18081은 시연 정책, 18082는 본인 식별, 18091은 Cloudflare 이메일 인증 뒤 중계다. |
| Portal | 공통 화면 서버, ERP·Assistant 중계, 장비 모의 관측. 모든 게이트웨이가 결국 이 서비스의 8080으로 연결된다. |

`serve.py`는 가상 스냅샷을 제공하는 별도 대안이고 같은 18089 포트를 쓸 수 있다. 조사 시 18089는 `live.py`였다. [정적 데모와 공개 서버 설명](../../ops/public-demo/README.md)
