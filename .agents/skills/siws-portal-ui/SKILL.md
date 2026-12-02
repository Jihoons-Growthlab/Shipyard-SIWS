---
name: siws-portal-ui
description: SIWS Portal의 홈, 관제, 지도, 셔틀, 대시보드 등 웹 화면이나 페이지 연결을 추가·수정할 때 사용한다.
---

# 포털 화면

1. [DESIGN.md](../../../DESIGN.md)의 핵심 규칙과 [디자인 명세 목록](../../../docs/design-system/README.md)에서 해당 화면 절을 읽는다. 비슷한 화면의 마크업과 `shared/design/siws.css`에서 필요한 컴포넌트만 확인한다.
2. 공통 토큰, 헤더, 테마 스크립트와 표·상태 컴포넌트를 재사용한다. 새 페이지는 `apps/portal/portal.py`의 기존 정적 페이지 분기와 진입 링크를 확인하고, API는 기존 프록시와 로그인 흐름을 따른다.
3. `tools/verify portal design`을 실행한다. 새 화면이 디자인 검사 목록에 포함되는지 확인한다. 변경한 화면에서 실제 조작과 좁은 폭을 점검하고, 데이터 조회가 있으면 정상·로딩·빈 결과·권한 오류 중 해당하는 상태를 확인한다.
