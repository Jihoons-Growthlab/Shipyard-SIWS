# SIWS 디자인 시스템 문서

핵심 규칙은 루트 [DESIGN.md](../../DESIGN.md)에 있다. 이 폴더는 그 규칙의 세부 명세다.

## 구성

```
shared/design/siws.css        Web 토큰 + 공통 헤더 + 공통 컴포넌트(유일한 원천)
docs/design-system/
  tokens.md                   토큰 표(siws.css에서 생성)
  components.md               공통 컴포넌트 명세
  layout.md                   헤더·브레이크포인트·플로팅 패널·레이어
  motion.md                   모션 규칙과 성능
  accessibility.md            접근성 기준
  portal.md erp.md digital-twin.md shuttle.md   서비스별 명세
  references/                 레퍼런스 해석과 출처
tools/design-check.py         문서·코드·Unity 미러 동기화 검사
```

## 변경 절차

1. 값을 바꾸거나 추가할 때는 `shared/design/siws.css`의 `:root`만 고치고, 다크 값이 필요한 토큰은 `:root[data-theme="dark"]`에도 같은 이름으로 넣는다. 새 Web 화면은 `siws.css` 바로 뒤에 `/design/siws-theme.js`를 불러온다(`tools/design-check.py`가 확인). 이름은 `--siws-<그룹>-<역할>` 형식으로 붙이고 용도 이름(예: `--siws-danger`)을 쓴다. 색상 값 이름(예: `--siws-red`)은 쓰지 않는다.
2. `tools/design-check.py --write`로 [tokens.md](tokens.md)의 표를 다시 생성한다.
3. `--siws-dark-*`를 바꿨다면 Unity `GrowthLabUI.uss`의 같은 `--gl-*` 값도 바꾼다.
4. `tools/verify design`과 변경한 앱의 검사(`tools/verify portal erp` 등)를 실행한다.
5. 공통 컴포넌트의 모양이나 동작을 바꿨다면 [components.md](components.md)를 함께 고친다.

## 레퍼런스를 SIWS 언어로 해석한 방식

| 레퍼런스 | 적용 범위 | SIWS에서 가져온 것 |
| --- | --- | --- |
| [Linear](references/linear.md) | ERP, Portal | 절제된 무채색 바탕에 액션 색 하나, 촘촘한 목록, 좌측 내비게이션의 선택 표시 |
| [IBM Carbon](references/carbon.md) | ERP, 관제 | 의미 색 체계, 40px 데이터 표, 정렬·필터 머리, 계획/실적 구분 |
| [Uber](references/uber.md) | 셔틀, 지도 | 지도 우선 배치, 출발·도착 마커, 경로 강조, 하단 운행 카드 |
| [Tesla](references/tesla.md) | Digital Twin | 어두운 HUD, 장면을 가리지 않는 플로팅 제어, 카메라 모드 전환 |
| [Apple HIG](references/apple.md) | 공통 | 모션 지속 시간과 감속 곡선, 레이어 깊이, 감속 모션, 44pt 터치 |

외부 DESIGN.md나 디자인 파일, 에셋, 코드를 복제하지 않았다. 각 레퍼런스 문서에 참고한 공개 자료와 라이선스 상태를 기록한다.
