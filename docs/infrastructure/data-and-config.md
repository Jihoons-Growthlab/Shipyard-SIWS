# 5, 8, 10. 데이터, 설정, worktree

## 5. PostgreSQL과 저장 위치

**실측** · ERP 프로세스에 `SHIPYARD_DATABASE_URL`과 `SHIPYARD_REDIS_URL`이 설정되어 있었다. PostgreSQL은 컨테이너에서 접속 가능했고, 읽기 전용 SQL로 DB 이름 `shipyard`, 데이터 디렉터리 `/var/lib/postgresql/data`, `public` 스키마의 테이블 101개를 확인했다. 테이블 데이터나 비밀번호는 출력하지 않았다.

**소스** · [ERP 실행 래퍼](../../apps/erp/shipyard-postgres)는 ERP 폴더로 이동하고 `.env`를 읽는다. Mac 루프백 `55432`의 PostgreSQL과 `56379`의 Redis 주소를 구성한다. [ERP의 connect](../../apps/erp/app.py#L118)는 PostgreSQL 모드에서 [storage.Postgres](../../apps/erp/storage.py#L30)를 선택하며 그 안에서 `psycopg.connect`를 호출한다. 앱 전용 공용 연결 풀은 소스에서 확인되지 않았다. PostgreSQL 모드에서는 부팅 시 Redis 연결과 ping도 요구한다. [connect_store 및 시작 코드](../../apps/erp/app.py#L741)

| 데이터 | 누가 쓰는가 | 실측 영속 위치 |
| --- | --- | --- |
| 업무 데이터, 계정과 권한, ERP 감사 및 로그인 이력 | ERP가 SQL로 조회·저장 | 컨테이너 `shipyard-postgres-1`, named volume `shipyard_postgres-data` → `/var/lib/postgresql/data` |
| 세션, 계정·권한 및 조회 캐시, 로그인 실패 카운터 | ERP 인증·캐시 계층 | `shipyard-redis-1`, `shipyard_redis-data` → `/data`. [Compose](../../apps/erp/compose.yaml)의 AOF 활성화 및 메모리 정책 참고. |
| 장비 모의 관측 | Portal의 [EquipmentFeed](../../apps/portal/equipment_feed.py#L34)가 InfluxDB HTTP API 사용 | `siws-equipment-influxdb-1`, `siws-equipment_influx-data` → `/var/lib/influxdb2`, `siws-equipment_influx-config` → `/etc/influxdb2`. Compose 초기 설정은 org `siws`, bucket `equipment`, 보존 168시간이다. 현재 버킷 정책과 수집 켜짐 여부는 인증 없이 검증하지 않았다. |
| 트윈 빌드와 오프라인 스냅샷 | Unity 빌드와 ERP 내보내기 도구 | WebGL 기본 `apps/twin/Builds/WebGL`, 내장 스냅샷 입력 `apps/twin/unity/Assets/ShipyardTwin/Runtime/Resources/ShipyardTwin/yard.snapshot.json`. [부팅 코드](../../apps/twin/unity/Assets/ShipyardTwin/Runtime/Bootstrap/ShipyardTwinBootstrap.cs#L65) |
| Ollama 모델 파일 | Ollama | `~/.ollama/models` 디렉터리가 존재하고 실행 프로세스에서 `OLLAMA_MODELS` 재지정은 관측되지 않았다. 기본 모델 저장 경로로 해석했다. |

Docker가 보고한 PostgreSQL 볼륨의 mountpoint는 `/var/lib/docker/volumes/shipyard_postgres-data/_data`다. 이는 Docker 엔진 관점의 경로다. Mac에서 프로젝트 폴더의 일반 파일처럼 직접 수정하는 용도로 쓰지 않는다. PostgreSQL 백업은 논리 백업 또는 Docker 백업 절차로 다룬다. `docker compose stop`은 컨테이너를 멈추며, `down -v`는 볼륨을 제거하는 명령이라 재시작 절차에서 제외한다.

Portal·Assistant·브라우저는 PostgreSQL에 직접 연결하지 않는다. Portal은 자체 장비 시계열만 InfluxDB로 보내고, ERP 업무 데이터는 REST 경계를 통과한다. ERP는 `--db <파일>`을 명시하면 SQLite를 사용한다. 경로를 별도로 지정하지 않은 기본 SQLite 이름은 `apps/erp/shipyard.sqlite3`이며, 실행 중인 8001의 메인 DB로 확인된 것은 PostgreSQL이다. [ERP 옵션](../../apps/erp/app.py#L757)

## 8. 설정과 환경변수

다음은 **키 이름과 역할**이다. 개별 값과 로그인 메일은 조사 결과에서 제외했다.

| 파일 또는 위치 | 설정과 역할 |
| --- | --- |
| [apps/erp/.env.example](../../apps/erp/.env.example), 로컬 `apps/erp/.env` | `SHIPYARD_DB_PASSWORD`, `SHIPYARD_REDIS_PASSWORD`는 Compose·래퍼 인증에, `VWORLD_API_KEY`는 지도 자료 요청에 쓰인다. 래퍼가 `SHIPYARD_DATABASE_URL`과 `SHIPYARD_REDIS_URL`을 만들어 Python에 전달한다. |
| [apps/erp/compose.yaml](../../apps/erp/compose.yaml) | PostgreSQL·Redis 이미지, Mac/컨테이너 포트, healthcheck, 볼륨. 프로젝트 이름 `shipyard`는 `tools/dev`에서 정한다. |
| [apps/portal/.env.example](../../apps/portal/.env.example), 로컬 `apps/portal/.env` | `SIWS_INFLUX_PASSWORD`와 `SIWS_INFLUX_TOKEN`. `tools/dev portal`이 로컬 파일을 프로세스에 넘기고 Portal은 토큰으로 InfluxDB 쓰기·조회 API를 호출한다. |
| [apps/portal/compose.yaml](../../apps/portal/compose.yaml) | InfluxDB 초기 계정·org·bucket, 8086, 볼륨. 프로젝트 이름 `siws-equipment`는 `tools/dev`에서 고정한다. |
| [Portal 시작 상수](../../apps/portal/portal.py#L15), [tools/dev](../../tools/dev) | `SHIPYARD_BIND_HOSTS`, `SHIPYARD_ALLOWED_HOSTS`는 각각 수신 주소와 허용 Host다. `SHIPYARD_ERP_URL`은 ERP 업스트림 기본 `http://127.0.0.1:8001/`. `SHIPYARD_TWIN_WEB`은 빌드 경로, `SHIPYARD_TWIN_URL`은 외부 트윈 주소, `SHIPYARD_UNITY_APP`과 `SHIPYARD_UNITY_DOWNLOAD_URL`은 데스크톱 앱과 다운로드 설정이다. `SIWS_ASSISTANT_PORT`는 Portal의 Assistant 대상 포트이자 래퍼의 Assistant 리스닝 포트다. |
| [apps/assistant/server.py](../../apps/assistant/server.py#L23) | `SIWS_ASSISTANT_ERP`, `SIWS_ASSISTANT_OLLAMA`, `SIWS_ASSISTANT_MODEL` 기본값은 각각 8001, 11434, `qwen3:4b`. 조사 시 실행 프로세스에서 이 세 변수의 재지정은 관측되지 않았다. |
| [tools/dev의 twin-run](../../tools/dev), [WebHost.cs](../../apps/twin/unity/Assets/ShipyardTwin/Runtime/Bootstrap/WebHost.cs), [YardDataSource.cs](../../apps/twin/unity/Assets/ShipyardTwin/Runtime/Data/YardDataSource.cs#L145) | 데스크톱은 `SHIPYARD_API_URL`, `SHIPYARD_API_TOKEN`을 사용한다. `SHIPYARD_API_USER`와 `SHIPYARD_API_PASSWORD`로 로그인하는 경로도 있다. 브라우저는 같은 출처와 탭의 `sessionStorage`에 보관된 ERP 토큰을 쓴다. |
| [apps/twin/tools/build-web.sh](../../apps/twin/tools/build-web.sh) | `UNITY`로 Unity 실행 파일을 바꿀 수 있다. 기본 Editor는 6000.3.23f1. WebGL 빌드가 Portal의 서비스 포트를 바꾸지는 않는다. |
| [ops/nginx/owner.conf.in](../../ops/nginx/owner.conf.in), [install-owner.py](../../ops/nginx/install-owner.py#L40) | Tailscale 본인 호스트와 사용자 식별 설정을 렌더링하고 LaunchAgent를 설치한다. `NGINX_BIN`, `TAILSCALE_BIN`으로 바이너리 지정 가능. 생성 파일에는 개인 식별 정보가 들어가므로 그대로 공유하지 않는다. |
| [ops/nginx/demo.conf](../../ops/nginx/demo.conf), [cloudflare-full.conf.in](../../ops/nginx/cloudflare-full.conf.in) | 각각 18081 시연 허용 목록, 18091 보호 Cloudflare 경로다. 실제 18091은 임시 폴더의 렌더링본을 쓰고 있다. 18083은 이전 임시 설정으로 저장소에 같은 원본 파일이 없다. |
| [ops/public-demo/tunnel.sh](../../ops/public-demo/tunnel.sh), [운영 매뉴얼](../../ops/public-demo/CLOUDFLARE.md) | `SIWS_TUNNEL_STATE`, `SIWS_ALLOWED_MAILS`, `CLOUDFLARED_BIN`, `NGINX_BIN`, `PYTHON_BIN`. 기본 상태 폴더는 `~/Library/Application Support/SIWS/cloudflare`. 조사 시 그곳에 관리용 PID·URL 파일이나 이메일 목록 파일이 없었다. |
| Ollama 실행 환경 | `OLLAMA_HOST`의 존재와 루프백 11434 바인딩 확인. `OLLAMA_MODELS` 재지정은 미관측. Ollama의 cwd는 과거 작업 폴더였고, 다른 SIWS worktree 등록을 뜻하지 않는다. |

## 10. Worktree 공유 범위

**실측** · `git worktree list --porcelain`은 저장소 루트의 `integration/monorepo` 한 곳만 반환했다. ERP의 cwd는 같은 트리의 `apps/erp`, Portal·Assistant·공개 게이트웨이의 cwd는 같은 트리의 루트였다. 8099 모의 서버는 그 트리의 Portal 폴더에서 실행되며 스크립트와 설정은 임시 작업 폴더에 있다. 독립한 두 번째 SIWS 업무 서버나 worktree별 Docker DB는 관측되지 않았다.

**소스에 근거한 가정** · worktree를 하나 더 만들어도 아래 설정값은 자동 분리되지 않는다.

| 항목 | 새 worktree에서 기본 명령을 그대로 실행하면 |
| --- | --- |
| ERP, Portal, Assistant | 같은 Mac의 8001·8080·8787을 사용하므로 같은 주소에서 두 번째 서버가 바인딩하지 못한다. ERP는 `--port`, Assistant는 `SIWS_ASSISTANT_PORT`를 쓸 수 있으나 Portal의 8080은 현재 소스 상수다. |
| PostgreSQL·Redis | 동일한 Docker 엔진에서 `-p shipyard`와 동일 호스트 포트를 사용한다. 컨테이너와 named volume을 같이 사용하거나 충돌한다. 실행 래퍼도 55432·56379를 고정한다. 저장소가 다르더라도 주 DB 대상이면 스키마 초기화·변경·시드의 영향이 겹칠 수 있다. |
| InfluxDB | `-p siws-equipment`, 8086과 고정 버킷을 사용한다. 프로젝트 이름만 바꿔도 포트 충돌이 남고 장비 수집 코드는 루프백 8086을 사용한다. |
| WebGL, SQLite 파일, 환경 파일 | 경로가 현재 트리 기준으로 해석되는 경우 트리별 파일이 될 수 있다. 단, 동일한 외부 경로 또는 DSN을 지정하면 공유된다. 별도 ERP를 테스트할 때는 미사용 포트, 전용 SQLite 파일 및 메모리 캐시를 함께 선택한다. |
| 외부 Nginx와 Cloudflare | Mac의 루프백 포트와 사용자 홈의 상태 폴더가 기준이다. worktree마다 나누려면 포트·런타임 경로 및 연결 대상까지 함께 변경해야 한다. |

현재 주 DB로 우연히 연결해서 테스트하는 것을 막으려면 [tools/verify](../../tools/verify)의 ERP 테스트를 우선 쓴다. PostgreSQL 격리 테스트가 필요할 경우에는 다른 Compose 프로젝트, 별도 노출 포트, 전용 볼륨, 일치하는 DSN을 한 묶음으로 구성한다.
