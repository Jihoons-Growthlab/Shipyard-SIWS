# 접근성

- **대비**: 본문 텍스트는 바탕 대비 4.5:1 이상. `--siws-text`, `--siws-text-secondary`, `--siws-text-muted`는 흰 바탕과 `--siws-bg-page` 위에서 기준을 만족한다. `--siws-text-subtle`, `--siws-text-disabled`는 보조 정보나 비활성 텍스트에만 쓴다. 의미 색 텍스트는 같은 계열 `-bg` 위에서만 쓴다.
- **색만으로 전달하지 않는다**: 상태는 텍스트·아이콘·선 모양(도보 점선, 통행 금지 파선)을 함께 쓴다. 노선은 색과 노선 이름을 함께 표시한다.
- **포커스**: 모든 상호작용 요소는 `:focus-visible` 3px `--siws-focus` 외곽선. 지도·3D 위에서도 같은 색을 쓴다. 포커스를 숨기지 않는다.
- **터치**: 터치 환경과 640px 이하에서 대상은 `--siws-touch-target`(44px) 이상. 인접 대상 간격은 4px 이상.
- **키보드**: 모달은 포커스를 가두고 Esc로 닫는다. 메뉴는 `<details>` 또는 `aria-expanded`. 표 정렬은 `aria-sort`, 토글은 `aria-pressed`, 현재 화면은 `aria-current`.
- **보조 기술**: 상태 변화 메시지는 `role="status"`, 오류는 `role="alert"`. 아이콘만 있는 버튼은 `aria-label`. 장식 SVG는 `aria-hidden="true"`.
- **모션**: `prefers-reduced-motion`을 지킨다([motion.md](motion.md)). 깜빡임은 초당 3회를 넘지 않는다.
- **언어**: `lang="ko"`, 줄바꿈은 `word-break: keep-all`. 숫자와 단위는 띄어 쓴다(예: `12 m`).
