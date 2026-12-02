# 설비 이상 알림 센터

## 목표와 완료 조건

- 장비 모의 계측(InfluxDB `equipment` 버킷, `apps/portal/equipment_feed.py`)에서 정격하중 초과, 비정상 선회·속도, 신호 끊김을 감지한다.
- 포털에 알림 목록 화면을 두고, 알림에서 ERP NCR 초안을 만들어 기존 ERP API(`POST /api/ncrs`)로 등록한다.
- 새 로직은 새 파일에 둔다. `menus.py`, `app.py`, `portal.py`, `portal/index.html`, changelog, README는 고치지 않고 필요한 변경을 이 기록에 남긴다.
- `apps/erp/whatif.py`(다른 세션의 일정 지연 시뮬레이터)는 건드리지 않는다.

## 브랜치·기준 커밋·수정 범위

- 브랜치 `feature/equipment-alerts`, worktree `.claude/worktrees/equipment-alerts`, 기준 커밋 `638a2b4`(integration/monorepo).
- 새 파일
  - `apps/portal/equipment_alerts.py`: 감지 규칙, 알림 수명주기(SQLite), 이상 주입 훈련, NCR 초안, 포털 경로 처리
  - `apps/portal/equipment-alerts.html`: 알림 목록·상세·NCR 초안 화면
  - `apps/portal/test_equipment_alerts.py`: 규칙·수명주기·훈련 단위 테스트, 실제 ERP 코드와 포털 핸들러를 쓰는 경로 테스트(소켓 없음)
  - 이 기록
- 수정한 공유 문서·도구(금지 목록 밖): `shared/contracts/README.md`(알림·NCR 연동 절), `docs/development.md`(주소표·실행), `docs/apps/portal.md`, `docs/design-system/portal.md`, `tools/design-check.py`(검사 대상에 새 화면 추가)
- ERP 코드는 바꾸지 않았다. `menus.py`·`app.py`도 바꿀 필요가 없다(아래 참고).

## 연결에 필요한 변경 (아직 적용하지 않음)

새 화면과 감지기는 `portal.py`가 불러야 동작한다. 지금 상태에서 `/equipment/alerts`는 404이고, 감지기는 실행되지 않는다.

### 1. `apps/portal/portal.py`

아래 diff를 그대로 적용한다. 원본 사본에 적용해 페이지 200, 세션 없는 데이터 요청 401, 기존 `/equipment/` 200, 피드 쓰기 래핑을 확인했고, 테스트 26개가 적용 전후 모두 통과했다.

```diff
@@ -9,6 +9,7 @@
 from pathlib import Path
 from urllib.parse import urlsplit

+import equipment_alerts
 from equipment_feed import ASSETS, CRANE_ROUTES, EquipmentFeed

 ROOT = Path(__file__).resolve().parent
@@ -29,6 +30,8 @@
              '.data':'application/octet-stream', '.json':'application/json', '.css':'text/css', '.png':'image/png',
              '.ico':'image/x-icon', '.svg':'image/svg+xml', '.jpg':'image/jpeg'}
 UPSTREAM = urlsplit(ERP_URL)
+# Equipment alert centre (apps/portal/equipment_alerts.py): rules over the feed, alerts, NCR drafts, drills.
+ALERTS = equipment_alerts.install(EQUIPMENT_FEED, ERP_URL)
 ASSISTANT_PORT = int(os.getenv('SIWS_ASSISTANT_PORT', '8787'))
 DOWNLOAD = os.getenv('SHIPYARD_UNITY_DOWNLOAD_URL', '')
 if any(url and urlsplit(url).scheme != 'https' for url in (DOWNLOAD,TWIN_URL)):
@@ -215,6 +218,8 @@
     def do_GET(self):
         if not self.allowed_host():
             return self.send(403, {'message':'지정된 로컬 주소에서 접속하세요.'})
+        if equipment_alerts.handle_get(self, ALERTS):
+            return
         if self.path in ('/assistant/health', '/assistant/widget.js'):
             return self.proxy_assistant(self.path)
         if self.path == '/':
@@ -295,6 +300,8 @@
     def do_POST(self):
         if not self.allowed_host() or self.headers.get('Origin') != f"http://{self.headers.get('Host')}":
             return self.send(403, {'message':'대시보드에서 요청하세요.'})
+        if equipment_alerts.handle_post(self, ALERTS):
+            return
         if self.path in ('/equipment/collection/start', '/equipment/collection/stop'):
             return self.equipment_collection(self.path.endswith('/start'))
         if self.path == '/assistant/chat' or self.path.startswith('/api/'):
@@ -334,8 +341,10 @@
     servers = [ThreadingHTTPServer((host, PORT), Portal) for host in BIND_HOSTS]
     stop_collector = threading.Event()
     collector = threading.Thread(target=EQUIPMENT_FEED.run, args=(stop_collector,), daemon=True)
+    detector = threading.Thread(target=ALERTS.run, args=(stop_collector,), daemon=True)
     try:
         collector.start()
+        detector.start()
         for server in servers:
             print(f'http://{server.server_address[0]}:{server.server_port}', flush=True)
         for server in servers[1:]:
```

- `handle_get`은 `/equipment/alerts…`만 처리하고 나머지는 `False`를 돌려준다. 기존 `/equipment/` 접두 경로보다 먼저 있어야 한다.
- `handle_post`는 호스트·Origin 검사 뒤에 둔다. 알림 경로는 자체적으로 JSON 크기(16 KB)와 형식을 확인한다.
- `install()`은 피드의 `write`를 감싸 훈련 중인 장비의 모의 표본만 바꾼다. 훈련이 없으면 표본을 그대로 넘긴다.

### 2. `apps/portal/index.html` (운영 홈 서비스 카드)

`configure()`에서 장비 모니터링 카드 바로 뒤에 추가한다. 전용 표지 이미지가 없어 장비 모니터링 사진을 같이 쓴다. 새 이미지가 필요하면 디자인 시스템의 "기존 이미지 자산 유지" 규칙에 따라 따로 정한다.

```js
  addApp({title:'설비 이상 알림',description:'정격하중 초과 · 비정상 선회·속도 · 신호 끊김 · NCR 초안',
    icon:'⚠', image:'/equipment-monitoring.jpg', url:'/equipment/alerts'});
```

장비 모니터링(`map.html`)에서 알림 센터로 가는 링크도 있으면 좋다. `map.html`은 금지 목록에 없지만 지도 화면 담당 범위라 이번에는 넣지 않았다.

### 3. `docs/changelog.md`

`## 2026-11-30` 표에 한 줄을 추가한다.

```md
| 설비 이상 알림 | 장비 계측(InfluxDB)에서 정격하중 초과(ERP 정격하중표·장비 정격), 비정상 선회·속도, 신호 끊김을 5초마다 감지해 포털 `/equipment/alerts`에 알림으로 모읍니다. 알림에서 NCR 초안을 만들어 기존 `POST /api/ncrs`로 등록하고 알림 번호와 연결합니다. 관리자는 이상 주입 훈련으로 전체 흐름을 확인합니다. ERP 크레인 계획 이틀치(지브 크레인 19대 × 86,400초)를 재현해 속도·선회 오탐 0건을 확인했습니다. |
```

### 4. `README.md`

- 첫 문단의 기능 나열에 "설비 이상 알림"을 넣는다: `… 생산 관제, 장비 모니터링, 설비 이상 알림, 야드 셔틀 길찾기, …`
- 앱 표의 포털 행 링크 글을 `[로그인, 운영 홈, 생산 관제, 장비 모니터링, 설비 이상 알림, 야드 셔틀 길찾기](docs/apps/portal.md)`로 바꾼다.

### 5. `apps/erp/menus.py`, `apps/erp/app.py`

바꿀 것이 없다. NCR 등록은 기존 `ncrs` 쓰기 동작과 권한(`/api/me`의 `actions`)을 그대로 쓰고, 정격·제원·배정은 기존 조회 경로(`equipment`, `equipment_specs`, `crane_kinematics`, `crane_load_charts`, `crane_assignments`)를 사용자 세션으로 읽는다. ERP에 "알림"을 저장하는 메뉴를 만들지 않은 이유는 아래 결정 근거에 있다.

### 6. `tools/verify portal` (선택)

지금은 Python 문법만 확인한다. 새 테스트를 같은 명령에 넣으려면 portal 분기에 `(cd apps/portal && python3 -B -m unittest test_equipment_alerts)`를 추가한다. 테스트는 네트워크·InfluxDB 없이 0.4초 안에 끝난다. 공유 검사 도구라 이번에는 고치지 않았다.

## 완료한 변경과 결정 근거

### 감지

- 감지기는 5초마다 Flux 조회 한 번으로 마지막으로 본 표본 이후의 계측을 모든 장비에 대해 읽는다. 조회 수는 장비 수와 무관하다. 겹쳐 읽은 표본은 장비별 마지막 시각으로 건너뛴다. 실제 센서가 같은 측정값을 쓰면 같은 규칙이 적용된다(`source` 태그는 알림 근거에 남긴다).
- 기준 초과가 연속 표본 2개일 때 알림을 연다. 하나짜리 튀는 값은 알림이 아니다. 신호가 끊긴 뒤에는 연속 횟수를 이어 세지 않는다.
- 정격하중: 지브 크레인은 ERP 정격하중표에서 현재 붐 각도의 작업 반경(붐 길이 × cos(붐 각도), 시뮬레이터와 같은 식)에 해당하는 정격을 쓴다. 표 사이 반경은 더 먼 점의 정격(`geometry.chart_capacity`와 같은 보수 규칙). 표가 없으면 `equipment_specs.capacity_t`. 피드는 하중을 1 t 단위로 저장하므로 0.5 t 반올림 여유를 둔다. 정격이 ERP에 없는 장비(데모 `GC-01` 등)는 추정하지 않고 "하중 판정 제외"로 화면에 표시한다.
- 선회: 연속 표본 사이 최단 각도 변화율이 6°/s(약 1 rpm)를 넘거나, ERP 크레인 정비 배정 중에 1° 넘게 선회하면 이상. 5초보다 떨어진 표본 사이는 계산하지 않는다.
- 속도: ERP 장비 유형별 제한(지브 3.6, 골리앗·갠트리 5, 트랜스포터 10, 지게차 15 km/h), 유형이 없으면 종류별 기본값(크레인 5, 중장비 10, 차량 30 km/h). 정비 중 이동도 이상이다. 기준값은 현장 규정이 아니라 데모 기준이다(미확인 항목 참고).
- 신호 끊김: 다른 장비가 계속 들어오는 동안 한 장비가 10초 넘게 조용하면 이상(60초 이상은 위험). 피드 전체가 멈춘 경우는 수집을 켠 지 10초가 지났을 때만 "피드 전체" 알림 하나로 표시하고, 관리자가 수집을 끈 것은 끊김으로 보지 않는다. 표본 사이 공백도 그 시간에 다른 장비의 표본이 절반 이상 있을 때만 끊김으로 본다(수집 재개 직후 오탐 방지).

### 알림 수명주기

- 장비·규칙마다 진행 중 알림은 하나(SQLite 부분 유니크 인덱스). 한 주기의 위반 표본은 장비·규칙별로 묶어 한 번 기록한다.
- 해소: 마지막 위반 뒤 15초 동안 정상 표본이 오면 해소. 신호 끊김은 표본이 다시 들어온 시각에 해소한다.
- 해소 뒤 60초 안에 다시 위반하거나, 같은 ERP 크레인 배정 안에서 다시 위반하면 같은 알림을 다시 열고 반복 횟수를 올린다. 실제 크레인 계획 재현에서 같은 작업의 인양마다 알림이 열려 하루 42건이던 것이 작업당 1건(4건)이 됐다.
- 저장 위치는 `SIWS_ALERTS_DB`(기본 `apps/portal/equipment-alerts.sqlite3`, `.gitignore`의 `*.sqlite3*`에 포함). ERP DB에 두지 않은 이유: 알림은 계측에서 파생된 운영 상태이고 ERP는 계획·실적의 원본이다. 사람이 판단해 발행한 NCR만 ERP에 들어간다. 관측 표본을 작업 실적의 근거로 쓰지 않는다는 기존 연동 기준과도 맞다.

### NCR 초안

- 초안은 서버가 만든다. 호선·블록은 감지 시각에 그 크레인의 ERP 배정이 있으면 그 배정에서 채우고(근거를 화면에 표시), 없으면 사용자가 고른다. 내용에는 장비, 발생·해소 시각(KST), 최대 측정값과 기준·근거, 작업 배정, 출처(`source=simulation`), 알림 번호, 훈련 여부와 "모의 계측 기반 초안" 문구가 들어간다(1000자 제한). 원인은 비워 두고(근거 없이 채우지 않음), 처리 방안은 "수리"를 제안값으로 둔다.
- 등록은 포털이 사용자의 세션으로 `POST /api/ncrs`를 호출한다. 번호, 입력 검증(발행일 ≤ 오늘, 호선–블록 일치, 처리 방안 목록), 권한은 ERP가 그대로 판단하고 오류 문구를 화면에 보여 준다. 성공하면 알림에 NCR 번호를 기록하고 알림을 확인 처리한다. 한 알림에는 NCR 하나만 연결된다(동시 클릭도 막음).

### 이상 주입 훈련

- 모의 계측은 정상 운전만 만들어 알림 화면을 시연·점검할 방법이 없어서 넣었다. 관리자만, 수집 중일 때만, 장비당 하나, 10~120초. 해당 장비의 모의 표본을 기록 직전에 바꾼다(정격의 120 % + 1 t, 제한의 140 % 속도, 매초 ±25° 선회, 표본 누락). 정격이 없는 장비에는 하중 훈련을, 선회 값이 없는 장비에는 선회 훈련을 제공하지 않는다.
- 훈련 중 생긴 알림은 "훈련" 표시가 붙고 NCR 초안에도 적힌다. InfluxDB에는 일반 모의 표본과 같은 형식으로 기록된다(장비 모니터링 화면의 최근 10분 이력에도 보인다).

### 화면

- 공통 헤더·내비게이션·세션, `siws-card`·`siws-chip`·`siws-table`·`siws-badge`·`siws-drawer`·`siws-modal`·`siws-toast` 재사용, 색·간격은 토큰만 사용. 심각도는 색과 함께 아이콘·글자(위험·경고·해소)로 표시한다.
- 요약 카드(진행 중 위험·경고, 미확인, 오늘 발생·NCR 연결)는 누르면 목록을 거른다. 상태·유형 칩과 검색, 5초 갱신(탭이 숨겨지면 멈춤, 실패 시 간격을 늘림), 새 진행 중 알림 토스트(위험은 자동으로 닫지 않음).
- 상세 서랍: 근거(기준 근거, 작업 반경, ERP 작업, 출처), 확인, NCR 초안, 장비 모니터링 링크(`/equipment/?asset=`), 최근 10분 계측 추이(기준선, 알림 구간, 10초 이상 공백 표시, 십자선 툴팁, 스크린리더용 요약). 주소 `?alert=<id>`로 바로 열린다.
- 720px 이하에서는 표가 카드형 행으로 바뀐다. 390px 폭에서 가로 넘침이 없는 것을 확인했다.

## 실행한 검사와 결과

| 검사 | 결과 |
| --- | --- |
| `python3 -B -m unittest test_equipment_alerts` (apps/portal) | 26개 통과. 규칙, 수명주기, 훈련, 포털 경로 + 실제 ERP 코드(임시 SQLite)로 NCR 등록·검증 오류 전달·중복 방지·관리자 전용·Origin 검사 |
| 같은 테스트를 `portal.py`에 위 diff를 적용한 사본에서 실행 | 26개 통과, 작업 폴더에 DB 파일 생성 없음 |
| 실제 ERP 크레인 계획 재현 (`yard.snapshot.json`: 레일 19대, 정격하중표 211점, 배정 6,157건; 2026-12-07·12-03 각 86,400초) | 속도 최대 0.72 km/h, 선회 최대 2.06°/s로 속도·선회 오탐 0건. 정격하중 초과는 하루 4건·9건(아래 미확인 항목 1) |
| 브라우저 (임시 ERP 8037 + 위 연결을 적용한 Portal 8097 + InfluxDB 대용 메모리 저장소, headless Chrome) | 정상 모의 운전에서 알림 0건. 하중·속도·신호 끊김 훈련이 10~15초 안에 알림으로 나타남. 상세 → NCR 초안(호선 H101 자동, 배정 근거 표시) → 등록 → `NCR-000001` 연결·확인 처리. 라이트·다크, 1440px·390px, 콘솔 오류 없음 |
| `tools/verify portal erp` | 보고 시점 결과를 PR·보고에 적는다 |

## 미확인 항목과 다음 단계

1. **재현에서 나온 정격하중 초과**: 스냅샷에는 `crane_lifts`가 없어 시뮬레이터가 추정 인양 지점(최대 반경의 70 %)을 썼고, 피어 러핑 크레인 등 4~5대가 반경 34~41 m에서 정격 22.5~27.5 t를 넘는 23.5~30 t를 들었다. ERP는 `crane_lifts` 저장 시 정격하중표로 반경을 검증하므로 실제 ERP 데이터에서는 나오지 않을 가능성이 크다. 운영 DB(서버 PC)로 같은 재현을 돌려 확인해야 한다. 나온다면 감지기가 아니라 시뮬레이터의 추정 인양 지점(`yardsim.add_jib_cranes`)이 정격을 확인하지 않는 문제다.
2. **실제 InfluxDB와 실제 계정으로는 확인하지 못했다.** 이 세션은 `.env`(토큰)를 읽을 수 없어 Flux 조회를 메모리 대용 저장소로 확인했다. 연결 후 서버 PC의 InfluxDB에서 `range(start: <RFC3339>)` 조회와 `pivot` 결과가 기존 `read_samples` 파싱과 맞는지 한 번 확인한다.
3. 속도·선회 기준값은 데모 기준이다. 실제 장비 사양·사내 규정 값이 정해지면 `SPEED_LIMITS_KMH`, `SLEW_LIMIT_DEG_S`를 바꾸거나 ERP 장비 제원에 필드를 두는 방안을 검토한다(ERP 스키마 변경이므로 별도 작업).
4. 포털 재시작 뒤 ERP 정격은 로그인한 사용자가 알림 화면이나 장비 모니터링을 열 때 읽힌다(포털은 ERP 계정을 갖지 않는다). 그 전에는 하중 판정을 하지 않고 화면에 "아직 읽지 못함"으로 표시한다. 장비 모니터링이 이미 읽은 크레인 계획이 있으면 그 장비 정격을 먼저 쓴다.
5. 알림 보관 기간·정리 정책은 아직 없다. InfluxDB(7일)와 달리 알림은 계속 쌓인다. 목록은 최근 500건까지 보여 준다.
6. 다음 단계: 위 연결 변경 적용 → `tools/dev portal` 재시작 → 관리자로 수집 시작 → 알림 화면에서 훈련 1회 → NCR 초안 확인. 그다음 미확인 항목 1·2를 운영 데이터로 확인한다.
