# Apple Human Interface Guidelines — 공통 인터랙션

**참고 자료**: https://developer.apple.com/design/human-interface-guidelines — Motion, Materials, Layout, Accessibility, Maps 항목.
**라이선스**: Apple 문서는 공개 열람 자료다. 원칙만 참고했고 SF 서체·SF Symbols·Apple 지도 스타일과 에셋을 쓰지 않았다.

| 원칙 | SIWS 적용 |
| --- | --- |
| 목적 있는 짧은 모션 | 80~400ms 단계, 카메라만 650ms, 감속 곡선 `ease-out` |
| 감속 모션 존중 | `prefers-reduced-motion`에서 지속 시간 1ms, 반복 1회 |
| 재질과 깊이 | 지도 위 유리 패널(`--siws-bg-glass` + blur), 그림자 단계 `xs~float` |
| 입력 피드백 | 호버 색 변화, 눌림 1px 이동, 포커스 외곽선 |
| 지도 위 플로팅 UI | 모서리 배치, 카메라 이동 영역에서 패널 제외 |
| 44pt 터치 대상 | `--siws-touch-target: 44px` |
