# 성능 측정

[프로젝트 개요](../README.md) · [인프라](apps/infrastructure.md)

README의 수치는 이 문서의 측정에서 가져옵니다. 측정은 2026-11-30에 한 번씩 수행했고, 같은 스크립트로 다시 잴 수 있습니다. 표본이 작아 경향을 보는 값이며, 부하 시험 결과가 아닙니다.

## 환경

| 항목 | 내용 |
| --- | --- |
| 앱 서버 | MacBook Air (Apple M4, 메모리 16GB). ERP·Portal·도우미 실행 |
| 데이터·추론 서버 | Samsung Odyssey 노트북 (GTX 1060 6GB, 드라이버 582.78). PostgreSQL 17, Redis 8, InfluxDB 2.7, Ollama `qwen3:4b` |
| 네트워크 | 같은 집 Wi-Fi, Tailscale 직접 연결(중계 서버 없음) |
| 데이터 | 테이블 102개, 행 약 4.8만 개, DB 24MB(복원 직후 기준). 호선 17척, 블록 1,027개, 탑재 계획 975건, 블록 이동 2,104건, 작업지시 199건 |
| 비교 기준 | "로컬"은 같은 데이터가 든 Mac의 Docker PostgreSQL·Redis에 ERP를 붙인 경우 |

## 결과

### DB 왕복과 N+1 쿼리

`tools/bench/db_probe.py`가 ERP와 같은 드라이버(psycopg)로 측정합니다.

| 항목 | 로컬 | 원격 (Windows) | 배율 |
| --- | ---: | ---: | ---: |
| `SELECT 1` 왕복 p50 / p95 (200회) | 0.17ms / 0.44ms | 20ms / 160ms | p50 약 118배 |
| 탑재 일정 계산 `erection_schedule()` SQL 호출 수 | 1,520번 | 1,520번 | 같음 |
| 같은 계산의 실행 시간 (3회 중앙값) | 0.49초 | 42초 | 약 86배 |

SQL 호출 수는 같고 왕복 비용만 달라졌습니다. 계획 975건을 처리하면서 블록마다 탑재 실적과 도크 예약을 따로 조회하는 N+1 구조라, 왕복이 100배 넘게 비싸지자 실행 시간도 같은 비율로 늘었습니다. p95가 p50의 8배인 것은 Wi-Fi 지연 변동 때문입니다.

### ERP API

`tools/bench/http_probe.py erp`가 로그인한 뒤 ERP API 12개를 한 번씩 호출하고(첫 호출), 이어서 3번 더 호출합니다(반복). ERP는 조회 결과를 Redis에 캐시하므로 반복 호출은 캐시를 탑니다.

| API | 응답 크기 | 로컬 첫 호출 | 원격 첫 호출 | 로컬 반복 p50 | 원격 반복 p50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `erection_schedule` (탑재 일정 제안) | 249KB | 0.55초 | **43.6초** | 4ms | 151ms |
| `hull_overview` | 11KB | 92ms | 1.9초 | 3ms | 152ms |
| `outfit_works` | 501KB | 25ms | 1.2초 | 5ms | 320ms |
| `moves` | 459KB | 22ms | 1.0초 | 5ms | 162ms |
| 나머지 8개 (`orders`, `ncrs`, BOM 등) | 0~50KB | 10~22ms | 0.5~1.3초 | 1~3ms | 120~130ms |

- 캐시가 비어 있을 때 탑재 일정 API는 43.6초가 걸립니다. 화면에서 먼저 잰 8.4초는 캐시가 일부 차 있던 상태였습니다.
- 캐시가 찬 상태에서도 원격은 요청마다 약 120ms가 더 듭니다. 로그인 세션 확인과 캐시 조회가 모두 Windows의 Redis·PostgreSQL을 오가기 때문입니다. 서버 분리가 디스크를 비운 대신 치른 비용입니다.

### 로컬 LLM

`tools/bench/http_probe.py ollama`로 같은 프롬프트에서 256토큰을 5번 생성했습니다(온도 0, 생각 모드 끔).

| 장비 | 생성 속도 p50 | 프롬프트 처리 p50 | 256토큰 전체 | GPU 적재 |
| --- | ---: | ---: | ---: | ---: |
| GTX 1060 6GB (Windows, CUDA) | 33.2 토큰/초 | 857 토큰/초 | 7.8초 | 100% |
| Apple M4 (Mac, Metal) | 33.8 토큰/초 | 1,155 토큰/초 | 7.8초 | 100% |

모델을 Windows로 옮겨도 생성 속도는 같습니다. 이전의 효과는 속도가 아니라 Mac의 디스크(모델 2.5GB)와 메모리(실행 중 약 3.2GB)를 비운 것입니다. 처음 잰 "초당 39토큰"은 5토큰만 생성한 값이라 이 측정으로 바로잡았습니다.

### 조선소 도우미

`tools/bench/http_probe.py assistant`로 포털을 거쳐 질문 3종을 2번씩 보냈습니다.

| 경로 | p50 | 범위 |
| --- | ---: | --- |
| 문장 질문 (ERP 조회 + 모델 답변) | 9.4초 | 2.1~14.3초 |
| 버튼 조회 (조회 도구만, 모델 없음) | 0.29초 | 최대 0.35초 |

응답 시간 대부분은 모델 생성입니다. 같은 질문도 답변 길이에 따라 2초에서 14초까지 달라집니다.

### Unity WebGL

| 항목 | 값 |
| --- | --- |
| 압축 전송량 | 41.9MB (데이터 30.1MB, wasm 11.6MB, 로더·프레임워크 0.1MB) |
| 같은 Mac에서 열 때 | 로고 인트로(최소 2.6초)가 끝날 때 엔진 준비 완료 (캐시 유무와 무관하게 2.7~2.9초) |

원격 기기에서는 전송량이 로딩 시간을 좌우합니다. 외부 회선에서의 로딩 시간은 재지 않았습니다.

### 장비 계측 수집

포털 수집기는 장비 6대(골리앗 2, 운반 2, 차량 2)와 ERP에 등록된 레일 크레인의 계측을 1초마다 InfluxDB에 기록하고 7일 보관합니다.

## 개선 순서

측정을 근거로 다음 순서로 개선합니다.

1. **N+1 제거:** `erection_schedule()`이 탑재 실적과 도크 예약을 한 번에 읽고 메모리에서 찾게 합니다. SQL 1,520번을 몇 번으로 줄이면 원격에서도 첫 호출이 1초 안쪽이 될 것으로 예상합니다. 변경 전후 결과가 같은지 테스트로 확인합니다.
2. **세션·캐시를 앱 가까이:** Redis를 Mac으로 되돌리면 캐시된 요청의 약 120ms가 줄어들 것으로 예상합니다. Redis는 데이터가 작고 잃어도 재로그인으로 복구되므로 디스크 부담이 거의 없습니다.
3. **네트워크 변동:** p95 160ms는 Wi-Fi 변동입니다. 서버 PC를 유선으로 연결하면 꼬리 지연이 줄어드는지 다시 잽니다.

## 다시 재는 방법

저장소 루트에서 실행합니다. 계정은 환경변수로만 넘기고, 출력에는 접속 주소와 계정이 남지 않습니다.

```sh
# DB (원격 / 로컬 비교)
apps/erp/shipyard-postgres ../../tools/bench/db_probe.py
SHIPYARD_DB_HOST=127.0.0.1 SHIPYARD_REDIS_HOST=127.0.0.1 apps/erp/shipyard-postgres ../../tools/bench/db_probe.py

# ERP API, 도우미 (로그인 필요)
SIWS_BENCH_USER=<아이디> SIWS_BENCH_PASSWORD=<비밀번호> python3 tools/bench/http_probe.py erp --base http://127.0.0.1:8001
SIWS_BENCH_USER=<아이디> SIWS_BENCH_PASSWORD=<비밀번호> python3 tools/bench/http_probe.py assistant --base http://127.0.0.1:8080

# 모델 생성 속도
python3 tools/bench/http_probe.py ollama --base http://<Ollama 주소>:11434
```

`SHIPYARD_DB_HOST`를 명령 앞에 주면 `.env`보다 우선합니다. 로컬 비교에는 Mac의 Docker DB(`tools/dev db-up`)가 같은 데이터로 떠 있어야 합니다.
