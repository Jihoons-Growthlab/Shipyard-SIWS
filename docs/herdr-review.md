# Herdr에서 Codex와 Claude 교차 리뷰

Herdr를 실행하고 작업할 worktree에서 Codex 또는 Claude Code를 연다. 두 CLI는 각자 평소 로그인 설정을 사용한다. 구현을 시작한 쪽이 수정, 테스트, 리뷰 반영과 최종 보고를 맡는다.

명령은 `tools/herdr-review`가 있는 체크아웃에서 사용할 수 있다. 작업 브랜치에 도구가 아직 들어오지 않았다면 그 worktree에서 이 도구의 절대 경로를 호출할 수 있다.

| 구현을 시작한 곳 | 요청 방법 |
| --- | --- |
| Codex | “구현하고 테스트한 다음 Herdr에서 Claude 교차 리뷰까지 반영해줘.” |
| Claude Code | “구현하고 테스트한 다음 Herdr에서 Codex 교차 리뷰까지 반영해줘.” 리뷰만 요청할 때는 `/siws-herdr-review`를 쓴다. |

구현 담당은 현재 worktree 안에서 다음 중 하나를 실행한다.

```sh
sh tools/herdr-review claude "변경 파일, 기준 커밋, 확인할 위험, 이미 실행한 검사"
sh tools/herdr-review codex "변경 파일, 기준 커밋, 확인할 위험, 이미 실행한 검사"
```

작업 기록이 있으면 `docs/handoffs/<작업명>.md` 경로를 함께 넘긴다. 커밋된 변경을 리뷰할 때도 시작 기준 커밋을 지정한다. 작업 범위에 비밀이나 전체 대화는 넣지 않는다.

명령은 동일 worktree를 읽는 별도 리뷰 터미널을 core에 연다. 패널에 배치되지 않은 터미널도 출력된 `herdr-app do terminal.peek --terminal <주소>`로 앱에서 열 수 있다. 필요하면 미리보기에서 탭으로 보관한다. 앱에 새 터미널이 아직 반영되지 않았다면 잠시 뒤 같은 명령을 다시 실행하거나, 앱의 셸에서 출력된 `hc attach <주소> --observe`로 본다(`Ctrl+\`로 나가기). 구현 담당은 출력된 `wait`와 `read`로 종료 상태와 `SIWS_REVIEW_COMPLETE` 줄을 확인한다. 시간 초과 시 같은 터미널에서 이어서 확인하고, 종료·완료 근거가 없으면 미완료로 기록한다.

Codex 데스크톱에서 Herdr 연결 권한을 요청하면 승인한다. 접속이 계속 막히면 Herdr 안에서 열린 Codex 또는 Claude Code에 같은 요청을 입력한다.

발견한 문제는 구현 담당이 수정하고 관련 검사를 다시 실행한다. 수정 범위가 크면 한 번 더 리뷰할 수 있다. 리뷰 담당은 재위임하지 않는다. 최종 보고에 리뷰 결과와 남은 검증을 남긴다.
