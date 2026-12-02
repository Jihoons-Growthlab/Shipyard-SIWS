# Shipyard

- 요청에 해당하는 앱만 탐색한다. ERP·Portal·Unity는 각각 `apps/erp`, `apps/portal`, `apps/twin`에 있다. Unity 작업은 [앱 지침](apps/twin/AGENTS.md)과 관련 작업 경로부터 읽는다.
- 실행·포트가 필요하면 [개발 가이드](docs/development.md), ERP–Twin 데이터 연동이 바뀌면 [연동 기준](shared/contracts/README.md)의 해당 절을 확인한다.
- PostgreSQL·InfluxDB·Ollama는 Tailscale로 연결된 서버 PC에서, Redis(세션·캐시)는 Mac에서 `tools/dev redis`로 실행한다. 구성과 되돌리는 방법은 [데이터·추론 서버 분리](docs/development.md#데이터추론-서버-분리)를 따른다. 조회 API는 SQL 수가 행 수에 비례하지 않게 작성하고, 성능 수치는 `tools/bench`로 재서 [성능 측정](docs/benchmarks.md)에 근거를 남긴다.
- UI를 만들거나 고치기 전에 [디자인 시스템](DESIGN.md)과 해당 서비스 명세를 읽는다. 공통 토큰·컴포넌트를 재사용하고, 디자인 시스템을 바꾸면 `tools/verify design`을 실행한다.
- 비밀과 로컬 DB는 Git에 올리지 않는다. 실행 중인 서버와 DB는 요청 범위에 따라 조작한다.
- 협업·검증·인수인계에는 [공통 작업 절차](docs/ai-workflow.md)의 해당 절을 적용한다. 재개할 때는 작업 기록과 현재 변경분부터 확인한다.
- 푸시·권한 검토·브라우저 점검·서비스 진단, ERP 조회 API·포털 화면·트윈 변경은 [공용 스킬](docs/ai-workflow.md#공용-스킬)을 따른다. 다른 에이전트의 작업 기록은 `python3 -B tools/handoffs.py <작업명>`으로 찾고, 마친 작업의 결정·검증·남은 항목을 같은 기록에 남긴다.
- Herdr에서 리뷰 외 에이전트를 백그라운드로 직접 띄울 때도 반환된 주소로 `herdr-app do terminal.peek --terminal <주소>`와 `hc attach <주소> --observe`를 안내한다. [Herdr 교차 리뷰](docs/herdr-review.md)
