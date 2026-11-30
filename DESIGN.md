# SIWS 디자인 시스템

Portal, ERP, 생산 관제, 야드 지도, 야드 셔틀, Digital Twin이 한 제품처럼 보이고 동작하게 하는 규칙이다. 이 파일에는 핵심 규칙만 두고, 세부 명세는 [docs/design-system](docs/design-system/README.md)에 둔다.

## 원천과 동기화

| 대상 | 원천 | 사용 방법 |
| --- | --- | --- |
| Web 토큰·공통 컴포넌트 | [`shared/design/siws.css`](shared/design/siws.css) | 각 페이지 `<style>`보다 먼저 `<link rel="stylesheet" href="/design/siws.css">`로 불러온다. Portal과 ERP가 같은 파일을 제공한다. |
| Unity 다크 테마 | `shared/unity-packages/com.growthlab.ui/Runtime/Resources/GrowthLabUI.uss`의 `--gl-*` | `siws.css`의 `--siws-dark-*`와 값이 같아야 한다. |
| 토큰 문서 | [tokens.md](docs/design-system/tokens.md) | 표는 `tools/design-check.py --write`로 생성한다. |
| 라이트·다크 테마 | `siws.css`의 `:root[data-theme="dark"]` + [`shared/design/siws-theme.js`](shared/design/siws-theme.js) | 모든 Web 화면이 `siws.css` 바로 뒤에 `<script src="/design/siws-theme.js"></script>`를 `<head>`에서 불러온다. 사용자가 헤더의 테마 메뉴에서 라이트·다크·시스템을 고르면 모든 화면에 같이 적용된다. |

토큰이나 공통 헤더를 바꾼 뒤 `tools/verify design`을 실행한다. 문서와 코드 값이 다르거나, 페이지가 공통 헤더를 다시 정의하거나, 정의되지 않은 토큰을 쓰면 실패한다.

## 핵심 규칙

1. **토큰만 쓴다.** 새 화면에서 색, 간격, 반경, 그림자, z-index, 지속 시간, easing을 숫자로 적지 않는다. 필요한 값이 없으면 `siws.css`에 토큰을 추가하고 문서를 다시 생성한다. 페이지 CSS의 기존 지역 변수(`--ink`, `--action` 등)는 토큰 별칭이다.
2. **액션 색은 하나다.** 밝은 화면의 상호작용 강조는 청록 `--siws-action` 계열만 쓴다. 상태는 `success · warning · danger · info · neutral · sim` 의미 색으로 표시하고, 색만으로 의미를 전달하지 않는다(라벨이나 아이콘을 함께 둔다).
3. **헤더는 공통이다.** 모든 Web 화면은 같은 72px 고정 헤더(HOON 워드마크 · SIWS 내비게이션 · 계정)를 쓴다. 페이지에서 헤더 위치, 높이, 브랜드 크기를 다시 정의하지 않는다. 본문 높이는 `var(--siws-header-h)` 기준으로 계산한다.
4. **업무 화면은 밀도, 공간 화면은 여백.** ERP·관제 표는 40px 행, 고정 열 머리, 숫자 정렬을 쓴다(Linear·Carbon). 지도·3D 화면은 화면 공간 UI를 가장자리 플로팅 패널로 모으고 장면을 가리지 않는다(Uber·Tesla).
5. **모션은 피드백일 때만 쓴다.** `--siws-dur-*`와 `--siws-ease-*`만 쓰고, transform·opacity만 애니메이션한다. 반복 애니메이션은 상태 표시(실시간, 로딩)에 한정하고 `prefers-reduced-motion`을 지킨다. 지도·3D는 변경된 객체만 갱신하고 전체 장면을 다시 그리지 않는다.
6. **겹치지 않게 배치한다.** 플로팅 패널은 레이어 토큰 순서(`map-ui < dropdown < header < drawer < modal < toast < tooltip`)를 따르고, 하단 바처럼 높이가 변하는 요소는 측정값이나 상태 클래스로 다른 패널을 밀어낸다. 터치 대상은 44px 이상으로 둔다.
7. **라이트·다크 둘 다 맞춘다.** 색은 토큰으로만 쓰므로 다크는 값만 바뀐다. 사진·지도·3D 위 HUD처럼 배경이 고정된 요소만 예외로 고정색을 쓰고, 지도 위 밝은 패널은 `--siws-bg-glass`를 쓴다.
8. **브랜드를 유지한다.** `HOON HEAVY INDUSTRIES` 락업, SIWS 이름, 기존 이미지 자산을 바꾸거나 새 로고를 만들지 않는다.

## 문서 지도

| 문서 | 내용 |
| --- | --- |
| [README](docs/design-system/README.md) | 구조, 변경 절차, 레퍼런스 해석 |
| [tokens](docs/design-system/tokens.md) | 전체 토큰 표(생성) |
| [components](docs/design-system/components.md) | 헤더, 버튼, 입력, 표, 배지, 오버레이, 상태 화면, 지도 마커 |
| [layout](docs/design-system/layout.md) | 헤더 높이, 브레이크포인트, 플로팅 패널 배치, 레이어 |
| [motion](docs/design-system/motion.md) | 지속 시간, easing, 상황별 모션, 성능 |
| [accessibility](docs/design-system/accessibility.md) | 대비, 포커스, 터치, 감속 모션 |
| [portal](docs/design-system/portal.md) · [erp](docs/design-system/erp.md) · [digital-twin](docs/design-system/digital-twin.md) · [shuttle](docs/design-system/shuttle.md) | 서비스별 화면 명세 |
| [references](docs/design-system/references/) | Linear, Carbon, Uber, Tesla, Apple HIG에서 가져온 원칙과 출처 |

## AI 코딩 에이전트 규칙

UI를 만들거나 고치기 전에 이 파일과 해당 서비스 명세를 읽는다. 위 핵심 규칙과 함께 다음을 지킨다.

- `siws.css`의 공통 클래스(`.siws-btn`, `.siws-badge`, `.siws-table` 등)와 페이지에 이미 있는 컴포넌트를 먼저 재사용한다. 같은 역할의 클래스를 새로 만들지 않는다.
- 디자인 시스템을 바꾸면 `siws.css`, 관련 문서, Unity 미러(`--gl-*`)를 같은 변경에서 맞추고 `tools/verify design`을 통과시킨다.
- 기능 구현을 이유로 공통 헤더, 브랜드, 레이아웃 규칙을 우회하지 않는다. 예외가 필요하면 해당 서비스 명세에 이유와 함께 기록한다.
