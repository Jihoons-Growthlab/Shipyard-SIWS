---
name: siws-service-check
description: SIWS 재부팅 후 기동, Mac과 서버 PC 간 연결 장애, ERP·포털·챗봇 응답을 진단하거나 요청한 서비스를 복구할 때 사용한다.
---

# 서버 상태 확인과 복구

1. 요청된 서비스만 점검하고, 복구는 요청이 있을 때만 한다. [개발 가이드의 실행·종료와 데이터·추론 서버 분리](../../../docs/development.md#데이터추론-서버-분리)를 확인한다. 서버 PC(PostgreSQL·InfluxDB·Ollama)와 Mac(Redis 및 앱)의 현재 배치에서 시작하고, 요청받은 서비스의 포트와 응답만 확인한다.
2. 로컬 앱 응답, 원격 의존성 연결, 로그인 후 데이터 조회를 구분한다. 미인증 요청의 401은 인증이 필요한 경로가 응답했다는 증거로만 사용한다.
3. 복구가 요청된 경우 멈춘 서비스부터 기존 기동 명령으로 복구한 뒤 로그와 HTTP 응답을 재확인한다. 서버 PC의 설정 변경이나 배치 전환이 필요한 경우 개발 가이드의 변경·복구 절차를 사용한다.

## 로그인 503 또는 원격 DB 타임아웃

1. Mac의 포털·ERP·Redis 리스너와 최근 ERP 로그를 확인한다. `POST /api/login`의 상태를 `401`(인증 실패), `429`(잠금 또는 게이트 제한), `503`(서비스 또는 저장소 장애)로 구분한다. 503은 본문으로 위치를 나눈다. `ERP 서버에 연결할 수 없습니다`는 포털이 ERP에 닿지 못한 것이고, `저장소를 사용할 수 없습니다`는 ERP가 Redis 또는 PostgreSQL에서 실패한 것이다. 어느 쪽인지는 ERP 로그의 오류 줄로 확인한다.
2. Windows의 Tailscale 연결, Ollama HTTP, PostgreSQL 포트와 실제 읽기 전용 `SELECT 1`, InfluxDB 응답을 별개로 확인한다. 포트 연결 성공은 PostgreSQL 쿼리 성공과 별도로 기록한다. Docker Desktop은 컨테이너가 멈춰도 포트 연결을 받아 주므로 포트 성공만으로 DB가 살아 있다고 판단하지 않는다. Docker를 거치지 않는 Ollama가 응답하는지 함께 보면 노트북·Tailscale 문제와 Docker 문제를 나눌 수 있다. 저장소 루트에서 ERP 런처로 기존 접속 설정을 쓰고, DB 주소·비밀번호는 출력하지 않는다.

   ```sh
   nc -z -G 3 <서버 Tailscale IP> 55432   # TCP 연결만 확인
   apps/erp/shipyard-postgres -c 'import os, psycopg
   try:
       with psycopg.connect(os.environ["SHIPYARD_DATABASE_URL"], connect_timeout=5) as c:
           c.execute("SELECT 1")
       print("PostgreSQL SELECT 1 OK")
   except Exception as error:
       raise SystemExit("PostgreSQL SELECT 1 실패: " + type(error).__name__)'
   ```

   샌드박스 안에서는 Tailscale 주소와 `.env` 읽기가 막혀 실패로 보일 수 있으므로, 이 두 명령은 승인을 받아 샌드박스 밖에서 실행한다.
3. Windows를 확인할 수 있으면 PowerShell에서 `(Get-CimInstance Win32_OperatingSystem).LastBootUpTime`, `docker info`, SIWS Compose 폴더에서 `docker compose -p siws-server ps -a`와 관련 컨테이너 로그를 본다. 최초 오류 시각과 부팅·컨테이너 시작 시각을 대조한다. 엔진, 컨테이너 상태, Tailscale 포트 전달의 어느 단계에서 실패하는지 남긴다.
