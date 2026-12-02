---
name: siws-twin-change
description: SIWS Unity 디지털 트윈의 길찾기, 객체 선택, 보행, 재생, UI를 변경하거나 macOS·WebGL 빌드를 검증할 때 사용한다.
---

# 디지털 트윈 변경

1. [Twin 앱 지침](../../../apps/twin/AGENTS.md)과 [작업별 경로](../../../apps/twin/docs/project-map.md)에서 해당 항목만 읽는다. UI면 [DESIGN.md](../../../DESIGN.md)와 Twin 디자인 명세를 함께 확인한다.
2. 씬·프리팹·UI 생성 변경은 `Authoring/`에서 한다. ERP 연동은 기존 DTO, 좌표계와 스냅샷 대체 동작을 확인하고, 공용화할 기능은 앱 지침에 따라 분리한다.
3. 코드 변경은 `tools/verify twin`으로 확인한다. 화면이나 조작 변경은 요청 대상 실행 환경에서 확인한다. WebGL 반영이 범위에 있으면 `apps/twin/tools/build-web.sh`로 빌드하고 포털의 `/twin/`에서 제공과 브라우저 동작을 구분해 확인한다.
