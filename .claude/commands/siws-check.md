---
description: 변경 앱에 맞는 SIWS 검사 실행과 결과 보고
---
검사만 한다(커밋·푸시·서버 재시작 없음). 현재 git diff와 사용자 요청으로 범위를 정하고, $ARGUMENTS가 있으면 우선한다.
1. docs/ai-workflow.md의 공통 검증 기준에 따라 저장소 루트에서 tools/verify에 변경 범위(erp, portal, twin, design, nginx)를 전달한다.
2. 화면 변경은 실행 중인 해당 화면에서 동작을 확인한다. 테스트 수집을 시작했다면 원래 수집 상태로 돌린다.
3. Unity 변경은 `.agents/skills/siws-twin-change/SKILL.md`를 따른다.
4. 문서만 수정했다면 변경분 공백, 상대 링크와 미디어 존재 여부를 확인한다.
실행 명령, 성공/실패, 실제로 확인하지 못한 항목을 보고한다. 실패를 수정한 뒤 관련 검사만 다시 실행한다.
