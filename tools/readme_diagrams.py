"""README 구조 그림(SVG)을 코드로 생성한다.

실행: python3 tools/readme_diagrams.py  → docs/media/readme/*.svg
그림의 수치·구성은 이 파일에서 고치고 다시 생성한다. 개인 접속 정보(IP, 기기 이름, 계정)는 넣지 않는다.
"""
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "media" / "readme"
FONT = "Pretendard, 'Apple SD Gothic Neo', 'Noto Sans KR', 'Malgun Gothic', sans-serif"

INK, SUB, MUTED, LINE, BG, CARD = "#14233a", "#4d5d74", "#7a889c", "#d5deea", "#f5f7fb", "#ffffff"
C = {
    "portal": "#3466c2", "erp": "#2b7a83", "twin": "#6a4fb8", "ai": "#2f8a57",
    "data": "#b9801a", "net": "#c0504d", "win": "#0a66c2", "mac": "#55606e",
}


class Svg:
    def __init__(self, w, h, title, desc):
        self.w, self.h, self.parts = w, h, []
        self.head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
                     f'role="img" aria-labelledby="t d"><title id="t">{escape(title)}</title><desc id="d">{escape(desc)}</desc>')
        colors = sorted(set(C.values()) | {MUTED})
        markers = "".join(
            f'<marker id="a{c[1:]}" markerWidth="9" markerHeight="9" refX="7" refY="4" orient="auto-start-reverse">'
            f'<path d="M0 0.5L8 4L0 7.5z" fill="{c}"/></marker>' for c in colors)
        self.parts.append(f"<defs>{markers}</defs>")
        self.parts.append(f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="18" fill="{BG}" stroke="{LINE}"/>')
        self.parts.append(f'<g font-family="{FONT}">')

    def text(self, x, y, s, size=14, weight=400, color=INK, anchor="start"):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
                          f'text-anchor="{anchor}">{escape(s)}</text>')

    def heading(self, title, sub):
        self.text(28, 42, title, 24, 700)
        self.text(28, 68, sub, 14.5, 400, SUB)

    def zone(self, x, y, w, h, label, color, note=""):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{color}" fill-opacity="0.05" '
                          f'stroke="{color}" stroke-opacity="0.45" stroke-dasharray="6 5"/>')
        self.text(x + 16, y + 24, label, 13.5, 700, color)
        if note:
            self.text(x + w - 16, y + 24, note, 12, 500, MUTED, "end")

    def card(self, x, y, w, h, title, lines=(), color=C["mac"], tag=""):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{CARD}" stroke="{LINE}"/>')
        self.parts.append(f'<rect x="{x}" y="{y + 10}" width="4" height="{h - 20}" rx="2" fill="{color}"/>')
        self.text(x + 18, y + 26, title, 15, 700)
        if tag:
            tw = 9 + 7.6 * len(tag)
            self.parts.append(f'<rect x="{x + w - tw - 12}" y="{y + 11}" width="{tw}" height="21" rx="10.5" '
                              f'fill="{color}" fill-opacity="0.12"/>')
            self.text(x + w - tw / 2 - 12, y + 26, tag, 11.5, 700, color, "middle")
        for i, line in enumerate(lines):
            self.text(x + 18, y + 47 + i * 19, line, 12.5, 400, SUB)

    def arrow(self, pts, color=MUTED, label="", at=0.5, dashed=False, both=False, lx=0, ly=-7):
        d = "M" + " L".join(f"{x} {y}" for x, y in pts)
        mid = f'marker-start="url(#a{color[1:]})" ' if both else ""
        dash = 'stroke-dasharray="5 4" ' if dashed else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" '
                          f'{dash}{mid}marker-end="url(#a{color[1:]})"/>')
        if label:
            (x1, y1), (x2, y2) = pts[int((len(pts) - 1) * at)], pts[min(len(pts) - 1, int((len(pts) - 1) * at) + 1)]
            mx, my = (x1 + x2) / 2 + lx, (y1 + y2) / 2 + ly
            tw = 10 + 7.2 * len(label)
            self.parts.append(f'<rect x="{mx - tw / 2}" y="{my - 13}" width="{tw}" height="19" rx="9.5" fill="{BG}" '
                              f'stroke="{LINE}"/>')
            self.text(mx, my + 1, label, 11.5, 600, color, "middle")

    def pill(self, x, y, s, color, size=12.5):
        tw = 18 + size * 0.62 * len(s) + size * 0.38 * sum(1 for ch in s if ord(ch) > 0x3000)
        self.parts.append(f'<rect x="{x}" y="{y}" width="{tw}" height="26" rx="13" fill="{color}" fill-opacity="0.1" '
                          f'stroke="{color}" stroke-opacity="0.35"/>')
        self.text(x + tw / 2, y + 17.5, s, size, 600, color, "middle")
        return tw

    def save(self, name):
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_text(self.head + "".join(self.parts) + "</g></svg>\n", encoding="utf-8")
        print("wrote", OUT / name)


def architecture():
    s = Svg(980, 600, "SIWS 시스템 구성",
            "브라우저는 포털 하나로 들어오고, 포털이 ERP와 도우미를 중계한다. 앱은 개발 Mac에서, PostgreSQL·Redis·InfluxDB·Ollama는 Tailscale로 연결된 Windows 서버에서 실행한다.")
    s.heading("SIWS 시스템 구성", "앱은 개발 Mac에서, 데이터와 AI 추론은 Windows 서버에서 실행합니다. 두 기기는 Tailscale 사설망으로 연결됩니다.")
    s.zone(20, 92, 214, 488, "접속", C["net"])
    s.zone(254, 92, 384, 488, "개발 Mac · 앱과 화면", C["mac"], "코드 수정·실행")
    s.zone(674, 92, 286, 488, "Windows 서버 · 데이터와 추론", C["win"], "GTX 1060")
    s.card(34, 130, 186, 92, "브라우저", ["Mac · Windows · iPhone", "포털 로그인 한 번"], C["portal"])
    s.card(34, 240, 186, 92, "Tailscale 접속", ["본인·지인 기기", "HTTPS → Nginx 게이트"], C["net"])
    s.card(34, 350, 186, 92, "외부 시연", ["Cloudflare 터널", "로그인 게이트 · 요청 제한"], C["net"])
    s.text(127, 486, "모든 입구는", 12.5, 500, SUB, "middle")
    s.text(127, 506, "Portal 8080 하나로", 12.5, 700, C["net"], "middle")

    s.card(274, 130, 344, 92, "Portal", ["화면 · ERP/도우미 프록시 · WebGL 제공", "장비 모의 계측 수집기"], C["portal"], "8080")
    s.card(274, 240, 344, 92, "생산관리 ERP", ["업무 API · 그룹/메뉴 권한 · 계획 계산", "Python 표준 HTTP · 외부 의존성 2개"], C["erp"], "8001")
    s.card(274, 350, 344, 92, "조선소 도우미", ["FastAPI · FastMCP 조회 도구", "포털이 질문 전달 · 사용자 권한으로 조회"], C["ai"], "8787")
    s.card(274, 460, 344, 92, "Unity 디지털 트윈", ["WebGL은 포털 /twin/ · macOS 앱", "ERP 계획으로 야드·탑재 재생"], C["twin"], "Unity 6")

    s.card(690, 130, 254, 92, "InfluxDB 2.7", ["장비 계측 시계열 · 7일 보관"], C["data"], "8086")
    s.card(690, 240, 254, 92, "PostgreSQL 17", ["업무 원본 · 102개 테이블"], C["data"], "55432")
    s.card(690, 350, 254, 92, "Redis 8", ["로그인 세션 · 캐시"], C["data"], "56379")
    s.card(690, 460, 254, 92, "Ollama · qwen3:4b", ["CUDA · 256토큰 생성 초당 33토큰"], C["ai"], "11434")

    for y in (176, 286, 396):
        s.arrow([(220, y), (246, y), (246, 176), (272, 176)] if y != 176 else [(220, 176), (272, 176)], C["net"])
    s.arrow([(400, 222), (400, 238)], C["portal"])
    s.arrow([(500, 350), (500, 334)], C["ai"])
    s.arrow([(446, 460), (446, 444)], C["twin"], dashed=True)
    s.text(456, 455, "ERP API (포털 경유)", 11, 500, C["twin"])
    s.arrow([(618, 176), (688, 176)], C["data"], "HTTP")
    s.arrow([(618, 286), (688, 286)], C["data"], "SQL")
    s.arrow([(618, 306), (652, 306), (652, 396), (688, 396)], C["data"], "세션", at=0.5, lx=0)
    s.arrow([(618, 420), (664, 420), (664, 506), (688, 506)], C["ai"], "추론", at=0.5, lx=0)
    s.parts.append(f'<rect x="642" y="100" width="26" height="472" rx="8" fill="{C["win"]}" fill-opacity="0.07"/>')
    s.parts.append(f'<text x="655" y="231" font-size="12" font-weight="700" fill="{C["win"]}" text-anchor="middle" '
                   f'transform="rotate(-90 655 231)">Tailscale</text>')
    s.save("architecture.svg")


def erp_to_twin():
    s = Svg(980, 470, "ERP가 디지털 트윈의 데이터 원천",
            "기준정보에서 BOM, MRP, 작업지시, 블록 이동, 탑재 계획으로 이어지는 ERP 데이터가 API와 스냅샷으로 Unity 트윈에 전달되어 재생된다.")
    s.heading("데이터가 없던 디지털 트윈 → 자재 소요 기반 ERP를 직접 만들어 원천으로",
              "ERP의 블록 이동·탑재 계획을 Unity에서 시뮬레이션으로 재생합니다.")
    steps = [("기준정보", "호선·블록·시설·장비"), ("설계 EBOM", "도면 리비전"), ("제조 MBOM", "공정·투입품"),
             ("MRP", "자재 소요·부족 근거"), ("구매·출고", "강재 로트 추적")]
    steps2 = [("작업지시·실적", "조립·공수"), ("블록 이동", "적치·운반 확정"), ("탑재 계획", "선후행·크레인 배정"),
              ("도크·안벽", "점유·선석")]
    x = 28
    for i, (t, sub) in enumerate(steps):
        s.card(x, 104, 168, 76, t, [sub], C["erp"])
        if i < len(steps) - 1:
            s.arrow([(x + 168, 142), (x + 188, 142)], C["erp"])
        x += 188
    s.arrow([(912, 180), (912, 198), (124, 198), (124, 216)], C["erp"])
    x = 28
    for i, (t, sub) in enumerate(steps2):
        s.card(x, 218, 192, 76, t, [sub], C["erp"])
        if i < len(steps2) - 1:
            s.arrow([(x + 192, 256), (x + 212, 256)], C["erp"])
        x += 212
    s.card(28, 336, 300, 100, "ERP API · 스냅샷", ["로그인 세션으로 조회 (온라인)", "빌드에 포함한 JSON (오프라인)"], C["portal"])
    s.card(372, 336, 580, 100, "Unity 트윈 재생",
           ["날짜별 야드 배치 · 트랜스포터 운반 · 골리앗 인양 · 도크 점유",
            "생산 관제 · 지도 · 도우미도 같은 호선·블록·시설·장비 ID로 연결"], C["twin"])
    s.arrow([(500, 294), (500, 316), (178, 316), (178, 334)], C["portal"])
    s.arrow([(328, 386), (370, 386)], C["twin"])
    s.text(952, 462, "연동 규칙(ID·좌표·시각): shared/contracts/README.md", 12, 500, MUTED, "end")
    s.save("erp-to-twin.svg")


def data_stores():
    s = Svg(980, 400, "데이터 목적별 저장소",
            "업무 원본은 PostgreSQL, 세션과 캐시는 Redis, 장비 계측은 InfluxDB, 자연어 응답은 로컬 Ollama가 맡는다. 쓰기는 ERP만 PostgreSQL에 한다.")
    s.heading("데이터 성격에 맞춘 저장소 분리", "모두 PostgreSQL에 넣지 않고, 읽기·쓰기 패턴과 보관 기간이 다른 데이터를 나눴습니다.")
    cards = [
        ("PostgreSQL 17", "업무 원본", ["호선·블록·BOM·작업지시", "관계·제약·트랜잭션이 필요", "ERP만 쓰고 나머지는 API로"], C["data"]),
        ("Redis 8", "세션·캐시", ["로그인 토큰과 조회 캐시", "만료(TTL)·빠른 조회", "잃어도 재로그인으로 복구"], C["data"]),
        ("InfluxDB 2.7", "장비 시계열", ["크레인·중장비·차량 계측", "1초 간격 쓰기 · 7일 보관", "기간 집계·최근값 조회"], C["data"]),
        ("Ollama", "로컬 LLM", ["qwen3:4b · GPU 추론", "자체 호스팅 추론", "질문·대화·조회 결과 처리"], C["ai"]),
    ]
    for i, (t, tag, lines, color) in enumerate(cards):
        s.card(28 + i * 236, 100, 218, 140, t, lines, color, tag)
    s.card(28, 264, 924, 108, "업무 원본과 장비 이력의 조회 경로",
           ["포털·트윈·도우미는 ERP API로 업무를 조회합니다. 포털의 장비 이력은 InfluxDB에서 읽습니다.",
            "트윈은 ERP에 연결할 수 없을 때 빌드에 포함한 스냅샷(JSON)으로 실행합니다.",
            "테스트는 임시 SQLite와 메모리 캐시로 돌려 실제 DB를 건드리지 않습니다 (tools/verify erp)."], C["erp"])
    s.save("data-stores.svg")


def server_split():
    s = Svg(980, 470, "Mac 디스크 부족을 서버 분리로 해결",
            "Mac 한 대에서 모든 서비스를 돌리던 구조에서, 데이터와 추론을 Windows 서버로 옮겼다. 여유 공간은 31GB에서 53GB가 되었고 Docker 이미지·캐시·모델을 정리하면 약 72GB가 된다.")
    s.heading("Mac 한 대 → Mac + Windows 서버", "디스크가 31GB 남은 상황에서, 상태를 가진 서비스만 옮기고 자주 고치는 앱은 Mac에 남겼습니다.")
    s.zone(28, 96, 330, 236, "이전 · Mac 한 대", C["mac"])
    s.card(46, 132, 294, 86, "앱 + DB + LLM + Unity", ["ERP · Portal · 도우미 · Unity 에디터 2개", "Docker 14GB · Ollama 모델 3.2GB"], C["mac"])
    s.card(46, 230, 294, 86, "여유 공간 31GB", ["228GB 중 · 빌드 산출물 누적", "개발 앱과 DB가 같은 기기에서 실행"], C["net"])
    s.arrow([(366, 214), (404, 214)], C["win"])
    s.zone(412, 96, 540, 236, "이후 · 역할 분리", C["win"])
    s.card(430, 132, 248, 86, "Mac · 개발", ["ERP · Portal · 도우미 · Unity", "코드 수정과 실행"], C["mac"])
    s.card(690, 132, 246, 86, "Windows · 데이터·추론", ["PostgreSQL · Redis · InfluxDB", "Ollama (GTX 1060 CUDA)"], C["win"])
    s.card(430, 230, 506, 86, "여유 공간 31GB → 53GB (+22GB)",
           ["안 쓰는 Unity 에디터 17GB · 데모 빌드 5.7GB 정리",
            "Docker 이미지·캐시·모델 19GB 정리 시 약 72GB (예정)"], C["ai"])
    metrics = [("DB 왕복 p50 (로컬 0.17ms)", "20ms"), ("탑재 일정 API (N+1 제거)", "43.6s → 1.4s"), ("이전 검증", "102개 테이블 행 수 일치"),
               ("되돌리기", "데이터 복원 → 주소 변경")]
    for i, (k, v) in enumerate(metrics):
        x = 28 + i * 233
        s.card(x, 352, 215, 88, k, [], C["win"])
        s.text(x + 18, y := 352 + 66, v, 19, 700, C["win"])
    s.save("server-split.svg")


def network():
    s = Svg(980, 440, "접속 경로와 보안 경계",
            "로컬, Tailscale, 인터넷 시연 세 경로가 각자의 게이트를 거쳐 포털에 도착하고, 업무 권한은 ERP가 최종 확인한다.")
    s.heading("접속 경로별 게이트, 권한은 ERP가 최종 확인", "입구마다 막는 방법이 다르고, 모든 경로는 포털을 거쳐 ERP의 그룹·메뉴 권한 검사를 받습니다.")
    rows = [("Mac 브라우저", "루프백 127.0.0.1", "직접 연결", "", C["mac"]),
            ("Tailscale 기기", "Tailscale Serve HTTPS", "Nginx 게이트", "본인 식별 · 시연 허용 목록", C["net"]),
            ("인터넷 시연", "Cloudflare 터널", "로그인 게이트 (live.py)", "Host·Origin 검사 · 로그인 분당 12회", C["net"])]
    for i, (a, b, gate, note, color) in enumerate(rows):
        y = 104 + i * 92
        s.card(28, y, 170, 72, a, [], color)
        s.card(232, y, 210, 72, b, [], color)
        s.card(476, y, 220, 72, gate, [note] if note else [], color)
        s.arrow([(198, y + 36), (230, y + 36)], color)
        s.arrow([(442, y + 36), (474, y + 36)], color)
        s.arrow([(696, y + 36), (716, y + 36), (716, 186), (734, 186)] if i != 1 else [(696, y + 36), (734, y + 36)], color)
    s.card(736, 104, 216, 164, "Portal → ERP", ["모든 입구가 모이는 곳", "ERP가 토큰·그룹·메뉴", "권한을 요청마다 확인", "도우미도 같은 권한 사용"], C["erp"])
    s.card(736, 286, 216, 80, "데이터 서버", ["tailnet 주소에만 포트 공개", "방화벽 100.64.0.0/10"], C["win"])
    s.text(28, 412, "서버 포트는 루프백 또는 tailnet에만 열고, 비밀번호·토큰은 .env(Git 제외)와 프로세스 환경변수에만 둡니다.",
           12.5, 500, SUB)
    s.save("network.svg")


def harness():
    s = Svg(980, 470, "AI 협업 개발 하네스",
            "저장소 문서로 컨텍스트를 주고, Claude와 Codex가 나눠 구현하며, 훅과 검증 스크립트, 교차 리뷰, 인수인계 문서로 품질과 보안을 지킨다.")
    s.heading("AI 에이전트를 팀원처럼 쓰기 위한 하네스", "규칙은 문서로, 검사는 자동으로, 리뷰는 다른 에이전트가. 사람은 방향과 최종 판단을 맡습니다.")
    steps = [("컨텍스트", ["AGENTS.md · CLAUDE.md", "연동 계약 · 작업별 경로"], C["portal"]),
             ("병렬 구현", ["Claude: 화면·상호작용", "Codex: 연동·통합 검증"], C["twin"]),
             ("자동 검사", ["편집 시 훅: 문법·JSON", "tools/verify 앱별 테스트"], C["erp"]),
             ("교차 리뷰", ["다른 에이전트가 재검증", "수정 전 실패 재현"], C["ai"]),
             ("인수인계", ["docs/handoffs · PR 본문", "미검증 항목 명시"], C["data"])]
    for i, (t, lines, color) in enumerate(steps):
        x = 28 + i * 188
        s.card(x, 104, 170, 104, t, lines, color, f"{i + 1}")
        if i < len(steps) - 1:
            s.arrow([(x + 170, 156), (x + 186, 156)], MUTED)
    s.zone(28, 232, 924, 112, "보안 가드레일", C["net"])
    guards = ["샌드박스 실행", ".env · ~/.ssh 읽기 차단", "비밀은 .gitignore", "개인 접속 정보 문서 제외",
              "실제 DB 대신 임시 SQLite 테스트", "공용 상태는 끝나면 원복"]
    x, y = 46, 270
    for g in guards:
        w = s.pill(x, y, g, C["net"])
        x += w + 10
        if x > 820:
            x, y = 46, y + 36
    s.card(28, 364, 452, 80, "검사 명령", ["tools/verify erp portal twin design · /siws-check", "ERP 90개 · Unity EditMode 테스트"], C["erp"])
    s.card(500, 364, 452, 80, "리뷰 예: 크레인 정격하중표", ["Codex 리뷰 → Claude 수정 → 수정 전 코드로 3건 실패 재현", "→ 수정 후 3/3 통과 → Codex 독립 재검증"], C["ai"])
    s.save("ai-harness.svg")


def assistant():
    s = Svg(980, 330, "조선소 도우미 흐름",
            "질문이 포털을 거쳐 도우미 서버로 가고, FastMCP 조회 도구가 사용자 권한으로 ERP를 읽은 뒤, Windows GPU의 로컬 모델이 근거와 함께 답한다.")
    s.heading("조선소 도우미 · 로컬 LLM + MCP 조회 도구", "사용자 권한으로 ERP를 조회하고, 답변과 함께 조회 근거를 표시합니다.")
    steps = [("질문", ["포털·ERP·트윈 화면", "\"SN2046 진행 알려줘\""], C["portal"]),
             ("도우미 서버", ["FastAPI · ERP 세션 확인", "질문에 맞는 도구 선택"], C["ai"]),
             ("MCP 조회 도구", ["호선·탑재·도크·크레인", "사용자 토큰으로 ERP 호출"], C["erp"]),
             ("로컬 모델", ["Ollama qwen3:4b", "질문 응답 p50 9.4초"], C["win"]),
             ("답변", ["근거 데이터 · 점유 차트", "관련 화면 링크 · 카메라 이동"], C["twin"])]
    for i, (t, lines, color) in enumerate(steps):
        x = 28 + i * 188
        s.card(x, 104, 170, 100, t, lines, color)
        if i < len(steps) - 1:
            s.arrow([(x + 170, 154), (x + 186, 154)], MUTED)
    s.card(28, 226, 924, 76, "왜 로컬 모델인가",
           ["Ollama는 자체 서버에서 질문·최근 대화·ERP 조회 결과를 받아 응답을 생성합니다.",
            "MCP 서버를 직접 구현해 같은 도구를 Claude Code 같은 외부 MCP 클라이언트에서도 쓸 수 있습니다 (/mcp/)."], C["ai"])
    s.save("assistant.svg")


if __name__ == "__main__":
    for fn in (architecture, erp_to_twin, data_stores, server_split, network, harness, assistant):
        fn()
