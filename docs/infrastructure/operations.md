# 6–7. 서버 운영과 장애 점검

아래 명령은 저장소 루트를 기준으로 한다. 조사는 읽기 전용으로 진행했다. 재시작 명령은 운영자가 영향 범위를 확인한 뒤 실행할 때 쓰는 참고 절차다.

## 6. 시작·종료·재시작

| 대상 | 시작 | 종료·재시작과 영향 |
| --- | --- | --- |
| Docker·ERP DB | Docker Desktop 실행 후 `tools/dev db-up` | `tools/dev db-stop`, 다시 `tools/dev db-up`. ERP와 Redis 세션 접근에 영향이 있다. 상태는 `tools/dev db-status`. 볼륨 보존을 위해 `down -v`를 사용하지 않는다. |
| InfluxDB | `tools/dev equipment-db-up` | `cd apps/portal`에서 `docker compose -p siws-equipment stop influxdb`; 다시 시작할 때는 위 명령. 장비 관측 저장과 조회에 영향이 있다. |
| ERP | `tools/dev erp` | 전경은 Ctrl+C 후 재실행. 분리 프로세스는 [아래 절차](#분리-프로세스-확인)로 종료 후 재실행. 시작 시 스키마 초기화·업그레이드·시드를 평가한다. 주 DB 대상으로 임시 테스트를 시작하지 않는다. [ERP 시작 코드](../../apps/erp/app.py#L757) |
| Portal | `tools/dev portal tailnet` | 전경 Ctrl+C 또는 확인한 분리 프로세스 종료 후 같은 명령. 이 명령의 `tailnet` 옵션은 조사 당시 8080의 루프백·Tailscale 바인딩을 재현한다. 장비 모의 수집은 Portal 프로세스의 메모리 플래그로 초기값이 꺼짐이다. |
| Ollama | 루프백으로 `OLLAMA_HOST=127.0.0.1:11434 ollama serve` | 자신의 서버 터미널에서 Ctrl+C 후 다시 실행. Assistant의 모델 추론에 영향. 기존 11434가 열려 있으면 중복 실행하지 않는다. |
| Assistant | `tools/dev assistant` | Ctrl+C 또는 확인한 분리 프로세스 종료 후 재실행. ERP와 Ollama가 올라온 뒤 health 확인. 포털 설정과 포트를 맞춘다. |
| 본인 Tailscale Nginx | 최초 설치 또는 구성 갱신 `python3 ops/nginx/install-owner.py` | 기존 LaunchAgent 재시작 `launchctl kickstart -k "gui/$(id -u)/local.siws.nginx-owner"`. 중지는 `launchctl bootout "gui/$(id -u)/local.siws.nginx-owner"`. 다시 로드하려면 설치 스크립트를 이용한다. 별도로 Tailscale Serve 라우팅이 필요하다. |
| Tailscale 시연 Nginx | 실제 마스터가 사용한 작업용 prefix를 확인한 뒤 `nginx -p <prefix>/ -c <저장소>/ops/nginx/demo.conf -g 'daemon off;'` | 같은 prefix와 설정으로 `nginx ... -t` 검사, `nginx ... -s reload`로 설정 반영, `nginx ... -s quit`로 종료. 설정의 상대 `temp/` 하위 디렉터리는 해당 prefix에 준비한다. |
| Tailscale Serve | `tailscale serve status`로 기존 연결 확인. [Tailscale Nginx 가이드](../../ops/nginx/README.md)의 본인용 8443 설정과 시연 443 적용 절차 참조. | 경로별 중지 예시는 `tailscale serve --https=8443 off`. 종료한 범위에 해당하는 HTTPS가 중단된다. 계정 공유·ACL 변경과 별도다. |
| Cloudflare 터널·게이트웨이 | 스크립트가 관리하는 환경은 `ops/public-demo/tunnel.sh start public` 또는 `start full` | 관리 중인 터널은 `stop public\|full`, 다시 `start public\|full` 또는 `restart public\|full`. 실제 명령에는 두 대상 중 하나를 넣는다. 임시 주소 재발급 시 호스트 검사를 사용하는 `live.py`나 Nginx도 새 주소와 함께 재구성한다. |
| Unity WebGL | `apps/twin/tools/build-web.sh` → `apps/twin/Builds/WebGL` | Unity는 빌드 도구이며 Portal이 결과물을 제공한다. 새 빌드 후 Portal이 실제로 읽는 디렉터리와 배포된 파일을 점검한다. 데스크톱 실행은 `tools/dev twin-run`. |

### 분리 프로세스 확인

실행 당시 백그라운드로 분리된 ERP·Portal·Assistant는 현재 터미널에서 Ctrl+C로 종료되지 않는다. 먼저 `lsof -nP -iTCP:<포트> -sTCP:LISTEN`으로 최신 PID를 확인하고, `ps -p <PID> -o pid,ppid,comm=`와 `lsof -a -p <PID> -d cwd,1,2 -Fn`으로 실제 앱과 로그를 대조한다. 사용자 서비스 관리자에 등록됐다면 그 관리자를 사용한다. 수동으로 띄운 프로세스만 해당 PID에 `kill -TERM <확인한_PID>`를 보낸다. 정적 파일 또는 WebGL 문제 때문에 우선 DB까지 재시작할 필요는 없다.

**실측상 예외** · 현재 Cloudflare는 과거 수동 실행이다. 18089의 PID/URL은 `apps/twin/Builds/public-demo-*/`에, 보호 18091 실행 설정과 로그는 `/private/tmp/siws-full-cloudflare-*/`에 있다. `tunnel.sh` 기본 상태 폴더에서는 관리용 PID·URL 파일이 발견되지 않았다. 따라서 지금 상태에서 스크립트의 `stop all`만으로 기존 수동 터널이 중지된다고 보면 안 된다. [cleanup 구현](../../ops/public-demo/tunnel.sh#L95)은 이름 패턴으로 여러 Cloudflare 터널과 `live.py`·`serve.py`를 종료한다. 필요한 수동 프로세스만 PID로 확인해 정리하는 편이 영향 범위를 좁힌다. 구형 18083 connector는 `local.siws.protected-preview-two` 등록도 확인됐으므로 그 작업을 정리할 때는 LaunchAgent 상태까지 확인한다. 이번 분석 중에는 종료하지 않았다.

## 7. 장애를 안쪽에서 바깥쪽으로 점검하기

1. **Mac·Docker.** Mac이 깨어 있고 네트워크가 연결돼 있는지 확인한다. `docker ps`, `tools/dev db-status`에서 컨테이너와 health를 확인한다. PostgreSQL은 `docker exec shipyard-postgres-1 pg_isready -U shipyard -d shipyard`, InfluxDB는 `curl --max-time 5 http://127.0.0.1:8086/health`로 확인할 수 있다. 이 체크는 애플리케이션 인증과 저장 성공까지 보장하지 않는다.
2. **ERP.** `curl -fsS --max-time 5 http://127.0.0.1:8001/api/meta`로 진입점을 확인한다. 200인데 로그인·조회가 실패하면 ERP 로그와 Redis/PostgreSQL을 확인한다. 메타 경로는 로그인·업무 SQL 실행의 테스트가 아니다.
3. **Portal·웹 트윈.** `curl -fsS --max-time 5 http://127.0.0.1:8080/config`를 호출하고 `/twin/` 및 브라우저 개발자 도구에서 빌드 파일의 상태를 확인한다. WebGL HTML이 200이어도 개별 JS·Wasm·데이터 파일이 404이거나 압축 전송 헤더가 잘못되면 로딩되지 않는다.
4. **Assistant·장비.** `curl -fsS http://127.0.0.1:8787/assistant/health`의 `ready`와 `curl -fsS http://127.0.0.1:11434/api/version`을 대조한다. 8787이 200이어도 `ready:false`이면 모델 준비 여부를 본다. 장비 관측만 비면 InfluxDB 토큰 설정의 유무, Portal의 수집 플래그와 관리자 권한을 확인한다.
5. **내부 입구.** 공개 18089와 보호 18091에 해당하는 호스트 이름으로 `curl -H 'Host: <해당_호스트>' http://127.0.0.1:18089/`처럼 확인한다. 숫자 IP를 기본 Host로 보내면 403이 정상이다. 리스닝 자체는 `lsof`로 확인한다. Tailscale은 `tailscale serve status` 및 해당 tailnet HTTPS 주소를 확인한다.
6. **인터넷 경계.** Cloudflare 주소에서 `curl --max-time 8 -sS -o /dev/null -w '%{http_code}\n' https://<공개_호스트>/`를 실행한다. 공개 홈의 200과 보호 주소의 이메일 인증 리디렉션이 정상 예시다. 인증 없는 업무 페이지의 303이나 API의 401은 공개 로그인 경로에서 의도된 응답이다. 오류가 난 계층을 찾은 뒤 해당 서비스만 복구한다.

| 증상 | 확인할 곳 |
| --- | --- |
| `curl: (6)`, DNS 해석 실패 | 주소가 현재 터널의 URL인지, 터널 로그에 `Tunnel not found`가 있는지 확인한다. 이번 조사에서 기존 두 주소에 이 증상이 있었다. |
| 502 또는 Cloudflare 터널 오류 | 커넥터 로그와 18089/18091, Portal 8080을 확인한다. 로그인·ERP만 실패하면 8001도 확인한다. |
| 403 | 예상된 Host, HTTPS Origin, Tailscale 소유자 식별과 ACL을 경로별로 확인한다. 인증에 의한 401과 구분한다. |
| 429 또는 503 | 로그인 요청 제한, ERP 계정 잠금, 게이트웨이 동시 처리 한도, 앱 업스트림 오류를 구분한다. 상태 코드 하나로 DDoS라고 단정하지 않는다. |

**로그 위치** · 현재 Portal은 `/private/tmp/siws-portal-localhost.log`, Assistant는 `/private/tmp/siws-assistant-localhost.log`, ERP는 작업 도구의 임시 `erp.log`에 stdout/stderr를 보내고 있었다. 정확한 현재 경로는 위의 `lsof` 명령으로 얻는다. Cloudflare는 기존 빌드·임시 폴더 또는 향후 스크립트 관리 상태 폴더를 확인한다. Nginx 본인 경로는 `~/Library/Application Support/SIWS/nginx-owner/nginx.log`, DB는 `docker compose logs`를 사용한다. 호스트 이름 해석 실패와 `Tunnel not found`는 직접 확인했지만, Mac 잠자기가 삭제의 직접 원인인지는 이번 조사에서 재검증하지 않았다. 이전 운영 기록에는 잠자기 및 네트워크 끊김이 함께 기록돼 있다. [Cloudflare 장애 기록](../../ops/public-demo/CLOUDFLARE.md)
