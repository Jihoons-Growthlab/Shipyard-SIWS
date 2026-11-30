# SIWS Cloudflare HTTPS 배포 수동 운영 매뉴얼

Cloudflare **퀵 터널**(`*.trycloudflare.com`)로 이 Mac의 SIWS를 HTTPS로 공개하는 방법이다. 시작, 점검, 재시작, 중지를 모두 `ops/public-demo/tunnel.sh` 하나로 처리한다.

---

## 1. 2026-11-28 접속 장애 원인

**결론: Mac이 잠자기 상태에 들어가 네트워크가 끊긴 사이 Cloudflare가 퀵 터널을 삭제했다. 그래서 기존 주소는 다시 살아나지 않는다.**

| 시각 (KST) | 일어난 일 | 근거 |
| --- | --- | --- |
| 11-27 11:54 / 12:59 | 공개 터널(18089)과 보호 터널(18091) 생성 | `cloudflared` 로그의 "quick Tunnel has been created" |
| 11-27 오후 ~ 11-28 | 배터리 상태에서 덮개가 닫혀 잠자기와 DarkWake를 반복. 연결이 계속 끊김 | `pmset -g log`: `Sleep … Using Batt`, 터널 로그: `network is unreachable` |
| 11-28 16:09 | 덮개를 열어 깨어남 | `Wake from Deep Idle … lid` |
| 11-28 16:10 | 재연결하자 `Unauthorized: Tunnel not found`가 나옴. 터널 3개(18083·18089·18091)가 모두 같은 증상 | 각 `cloudflared.log` |

- 퀵 터널은 계정 없이 만드는 **임시 터널**이다. 연결이 오래 끊기면 Cloudflare가 터널을 지운다. 지워진 주소는 DNS에서도 사라진다(`curl` 종료 코드 6, "호스트를 찾을 수 없음").
- `cloudflared` 프로세스는 아직 살아서 재시도하고 있다. 하지만 서버 쪽에 터널이 없어서 **절대 복구되지 않는다**. 해결 방법은 새 터널을 만드는 것뿐이다. 새 터널은 **주소가 바뀐다**.
- 로컬 서비스는 정상이었다. ERP 8001과 Portal 8080은 200을 반환했고, live.py 18089와 Nginx 18091도 응답했다.
- 주소가 바뀌면 그 주소를 쓰는 곳도 다시 띄워야 한다. `live.py <호스트>`와 Nginx 설정(`__SIWS_FULL_HOST__`)에 주소가 들어 있기 때문이다. 이 순서는 `tunnel.sh restart`가 자동으로 처리한다.

### 재발 방지
- 공개 중에는 **전원 어댑터를 연결**하고 덮개를 열어 둔다. `tunnel.sh`는 터널이 살아 있는 동안 `caffeinate -ims`로 잠자기를 막는다. 다만 배터리 상태에서 덮개를 닫으면 macOS가 강제로 잠자기에 들어가므로 막을 수 없다.
- 주소가 계속 유지되어야 한다면 Cloudflare 계정과 본인 도메인으로 **이름 있는 터널(named tunnel)** 을 만드는 방법을 고려한다(7절).

---

## 2. 구조

```text
[공개·SIWS 로그인]
브라우저 ─HTTPS─▶ Cloudflare (xxx.trycloudflare.com)
                     │ 퀵 터널 (cloudflared, http2)
                     ▼
               127.0.0.1:18089  ops/public-demo/live.py   ← 로그인 쿠키 확인, /mcp·/launch 차단
                     ▼
               127.0.0.1:8080   Portal (apps/portal/portal.py)
                     ▼
               127.0.0.1:8001   ERP    (apps/erp/app.py)  → PostgreSQL 55432 / Redis 56379 (Docker)

[보호·이메일 인증(Cloudflare Access One-Time PIN)]
브라우저 ─HTTPS─▶ Cloudflare Access (허용 이메일만) ─▶ 퀵 터널
               127.0.0.1:18091  Nginx (ops/nginx/cloudflare-full.conf.in에서 생성)
                     ▼
               127.0.0.1:8080   Portal ─▶ 8001 ERP
```

| 구성 | 포트 | 정의 위치 |
| --- | --- | --- |
| ERP | 8001 | `apps/erp/app.py`, 실행은 `tools/dev erp` |
| Portal | 8080 | `apps/portal/portal.py`, 실행은 `tools/dev portal` |
| 챗봇 (선택) | 8787 | `tools/dev assistant` |
| 공개 게이트웨이 | 18089 | `ops/public-demo/live.py` |
| 보호용 Nginx | 18091 | `ops/nginx/cloudflare-full.conf.in` (템플릿) |
| 스냅샷 데모 (대안) | 18089 | `ops/public-demo/serve.py`, 로그인 없는 가상 데이터. [README](README.md) 참고 |

이 매뉴얼과 별개로 본인용 Tailscale HTTPS(`:8443` → Nginx 18082)도 있다. [ops/nginx/README.md](../nginx/README.md)에 정리되어 있으며 `tunnel.sh`는 이 구성을 건드리지 않는다.

---

## 3. 파일 위치

| 파일 | 용도 |
| --- | --- |
| `ops/public-demo/tunnel.sh` | **수동 운영 스크립트**(메뉴와 하위 명령) |
| `ops/public-demo/CLOUDFLARE.md` | 이 문서 |
| `ops/public-demo/live.py` | 공개 주소용 SIWS 로그인 게이트웨이 |
| `ops/public-demo/serve.py`, `prepare.py` | 스냅샷 데모 빌드와 서버 |
| `ops/nginx/cloudflare-full.conf.in` | 보호 주소용 Nginx 템플릿 |
| `~/Library/Application Support/SIWS/cloudflare/` | 실행 상태 폴더(Git 제외) |
| ├ `allowed-mails` | 보호 주소에 들어올 수 있는 이메일. 한 줄에 하나, **직접 작성** |
| ├ `public/` | `url.txt`, `cloudflared.log`, `live.log`, `*.pid` |
| └ `full/` | `url.txt`, `cloudflared.log`, `nginx.conf`(생성됨), `nginx.err`, `*.pid` |

환경변수로 경로를 바꿀 수 있다: `SIWS_TUNNEL_STATE`(상태 폴더), `SIWS_ALLOWED_MAILS`(공백으로 구분한 이메일, 파일보다 우선), `CLOUDFLARED_BIN`, `NGINX_BIN`, `PYTHON_BIN`.

---

## 4. 메뉴

저장소 루트에서 실행한다.

```sh
ops/public-demo/tunnel.sh
```

```text
== SIWS Cloudflare 터널 ==
 1) 상태 보기            2) 공개 주소 점검
 3) 공개(로그인) 시작     4) 보호(이메일) 시작
 5) 전체 재시작          6) 전체 중지
 7) 예전 프로세스 정리    q) 종료
```

메뉴 없이 명령으로 실행할 수도 있다(대상: `public` | `full` | `all`, 생략하면 `all`).

| 명령 | 동작 |
| --- | --- |
| `tunnel.sh status` | 로컬 포트 응답, 각 터널 주소와 외부 응답 코드, `Tunnel not found` 경고, 실행 중인 cloudflared 목록 표시 |
| `tunnel.sh check` | 공개 주소 보안 점검(5-3절 기대값) |
| `tunnel.sh start public` | 터널 생성 → 주소 확인 → `live.py <호스트>` 실행 |
| `tunnel.sh start full` | 허용 이메일로 보호 터널 생성 → Nginx 설정 생성 → Nginx 실행 |
| `tunnel.sh restart all` | 중지한 뒤 새 주소로 다시 시작 |
| `tunnel.sh stop all` | 이 스크립트가 띄운 프로세스 종료 |
| `tunnel.sh cleanup` | **이 스크립트를 쓰기 전에 손으로 띄운** 터널·live.py·Cloudflare용 Nginx 정리. 본인용 Tailscale Nginx와 `demo.conf` Nginx는 종료하지 않음 |

---

## 5. 절차

### 5-1. 처음 한 번
```sh
mkdir -p ~/Library/Application\ Support/SIWS/cloudflare
printf '%s\n' 'me@example.com' 'friend@example.com' > ~/Library/Application\ Support/SIWS/cloudflare/allowed-mails
```
`cloudflared`와 `nginx`는 Homebrew로 설치되어 있어야 한다(`brew install cloudflared nginx`).

### 5-2. 지금처럼 접속이 안 될 때 (복구)
1. 로컬 서비스를 확인한다: `ops/public-demo/tunnel.sh status`
   - ERP나 Portal이 `000`이면 각 터미널에서 `tools/dev db-up`, `tools/dev erp`, `tools/dev portal`을 실행한다.
2. 이번 장애처럼 예전에 손으로 띄운 프로세스가 남아 있다면 한 번만 정리한다.
   ```sh
   ops/public-demo/tunnel.sh cleanup
   ```
3. 새로 시작한다.
   ```sh
   ops/public-demo/tunnel.sh start all      # 또는 메뉴 5
   ```
4. 출력된 **새 주소**를 사용자에게 다시 전달한다. 예전 주소는 다시 쓸 수 없다.
5. 1~2분이 지난 뒤 점검한다: `ops/public-demo/tunnel.sh status`, `ops/public-demo/tunnel.sh check`
   - 새 주소의 DNS가 퍼지는 데 수십 초가 걸린다. 직후에 `000`이 나오면 잠시 기다린다.

이후로는 `restart all` 한 번이면 복구된다.

### 5-3. 공개 주소 점검 기대값 (`check`)
| 경로 | 기대 | 의미 |
| --- | --- | --- |
| `/` | 200 | 로그인 화면 |
| `/erp/` | 303 | 미로그인 상태라 홈으로 이동 |
| `/api/me`, `/assistant/health`, `/.env`, `GET /api/login` | 401 | 로그인 필요 |
| `/mcp/` | 404 | 웹에 제공하지 않음 |

보호 주소는 로그인하지 않은 브라우저(시크릿 창)로 열어 **Cloudflare 이메일 PIN 화면**이 나오는지 확인한다. 허용 이메일로 PIN을 받아 들어간 뒤 SIWS 로그인이 동작하는지도 확인한다.

### 5-4. 공개 중단
```sh
ops/public-demo/tunnel.sh stop all
```
터널 프로세스를 종료하면 바로 외부 접속이 끊긴다. ERP와 Portal은 계속 실행된다.

---

## 6. 문제 해결

| 증상 | 원인 | 조치 |
| --- | --- | --- |
| 브라우저에서 "사이트에 연결할 수 없음", DNS 오류 | 퀵 터널이 삭제됨 | `restart`로 새 주소를 만든다 |
| 로그에 `Unauthorized: Tunnel not found` | 위와 같음(잠자기나 장시간 네트워크 끊김 후) | `restart` |
| 로그에 `network is unreachable` 반복 | Mac이 오프라인이거나 잠자기 상태 | 네트워크와 전원을 확인한다. 짧게 끊긴 경우 저절로 다시 연결된다 |
| 외부에서 502 / "SIWS 서버 연결을 확인하세요" | Portal 8080이나 ERP 8001이 꺼짐 | `tools/dev portal`, `tools/dev erp` 실행 |
| 외부에서 403 "지정된 SIWS 주소에서 접속하세요" | live.py나 Nginx가 예전 주소로 떠 있음 | `restart`(주소와 게이트웨이를 함께 갱신) |
| `start` 시 "포트 18089/18091 사용 중" | 예전 프로세스가 남아 있음 | `cleanup` 후 `start` |
| "허용 이메일이 없습니다" | `allowed-mails` 파일이 없음 | 5-1 참고 |

로그 위치: `~/Library/Application Support/SIWS/cloudflare/{public,full}/cloudflared.log`
최근 오류만 보기: `grep -E 'ERR|WRN' ~/Library/Application\ Support/SIWS/cloudflare/public/cloudflared.log | tail`

---

## 7. 주소를 고정하려면 (선택)

퀵 터널은 가동 시간을 보장하지 않으며 재시작할 때마다 주소가 바뀐다. 고정 주소가 필요하면 다음과 같이 한다.

1. Cloudflare 계정에 도메인을 연결하고 `cloudflared tunnel login`을 실행한다.
2. `cloudflared tunnel create siws`를 실행한 뒤 `cloudflared tunnel route dns siws siws.<도메인>`으로 DNS를 연결한다.
3. `~/.cloudflared/config.yml`의 ingress에 `siws.<도메인>` → `http://127.0.0.1:18091`을 지정한다. 이메일 인증은 Zero Trust 대시보드의 Access 애플리케이션에서 설정한다.
4. 이 방식으로 바꾸면 `live.py`의 호스트 검사(`*.trycloudflare.com`만 허용)와 Nginx 템플릿의 호스트를 새 도메인에 맞게 수정해야 한다.
