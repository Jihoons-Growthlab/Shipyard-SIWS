---
description: SIWS 변경을 Herdr에서 Codex에 교차 리뷰 요청
---

[Herdr 교차 리뷰](../../docs/herdr-review.md)를 따른다. 현재 worktree에서 관련 파일·기준 커밋·실행한 검사를 정리해 `sh tools/herdr-review codex "범위와 검증 결과"`를 한 번 실행한다. `$ARGUMENTS`가 있으면 범위에 반영한다. 출력된 앱 미리보기·읽기 전용 접속 명령을 사용자에게 전달하고, `wait`·`read`로 리뷰 완료와 결과를 확인한다. 파일 변경과 최종 검증은 구현 담당이 수행한다.
