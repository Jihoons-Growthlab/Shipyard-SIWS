---
name: siws-pre-push
description: SIWS Git 푸시를 준비하며 변경분에 맞춰 문서·개발 기록을 갱신하고 비밀 혼입과 회귀를 확인한다.
---

# SIWS 푸시 준비

1. 커밋·푸시는 사용자가 요청할 때만 한다. 현재 worktree, 푸시할 브랜치, 대상 원격과 기준 ref를 확인한다. 변경 요약과 관련 diff부터 읽고 다른 작업의 미커밋 변경은 구분한다.
2. 사용자 기능·진입 경로는 `README.md`와 해당 앱 문서, 완료된 변경은 `docs/changelog.md`, 실행·서비스 변경은 `docs/development.md`, API·업무 규칙은 해당 명세에 반영한다. 성능 수치는 재현 가능한 측정 결과가 있을 때 `docs/benchmarks.md`에 기록한다. 추가한 상대 링크와 이미지 경로, 생성 파일 원천을 확인한다.
3. 변경 범위의 `tools/verify`를 실행하고 UI 흐름이 바뀌면 `siws-browser-smoke`로 재현한다. 결과와 남은 확인은 해당 PR 또는 `docs/handoffs/<작업명>.md`에 기록한다.
4. `python3 -B tools/pre_push.py --base <원격 기준 ref> --head <푸시할 브랜치>`로 푸시 범위를 검사한다. 새 브랜치는 같은 원격에 이미 있는 분기 기준을 쓴다. 이전 커밋의 금지 파일은 후속 삭제로 해결되지 않으므로 정리 범위를 사용자와 합의한다. 결과에는 경로와 판정만 남긴다.
5. 요청된 경우에만 확인한 원격·브랜치로 푸시한다. 검사 실패와 건너뛴 검사를 결과에 명시한다.

`tools/git-hooks/pre-push`는 터미널 Git 푸시에서도 커밋을 검사하는 훅이다. 연결과 검사 범위는 [공통 작업 절차](../../../docs/ai-workflow.md#푸시-전-검사)를 참고한다.
