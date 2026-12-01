# M51 단계별 상태 기록 (LangGraph Time Travel, 9주차 Module 3)

- 기간: 2026-12-01
- 브랜치: `feat/state-history`
- 이론 근거: 9주차 Module 3 UX and Human-in-the-Loop — `get_state_history`로 저장된 checkpoint를 거슬러 읽는 Time Travel

## 요약

- **한 일:** SqliteSaver가 노드마다 저장한 checkpoint를 `get_state_history`로 읽어, 핵심정보 검증 탭에 "단계별 상태 기록" 패널을 붙였다. 각 단계마다 끝난 노드, 다음 노드, 담당자 검토 대기 여부, 판정, 추가·변경된 State 키를 보여준다.
- **결과:** 상수도관 offline 실경로에서 checkpoint 5개(입력 → T1 → 나라장터 조회 → T1.5 검증 → 담당자 검토 대기)를 화면에서 확인했다. 승인까지 끝난 기존 실행은 12단계(승인 뒤 T2·T3·T4 포함)로 읽힌다. Python 전체 101개, 웹 35개 테스트를 통과했다.
- **남은 일:** 읽기 전용이다. 과거 checkpoint에서 다시 실행하는 replay·fork는 판정 결과를 바꿀 수 있어 넣지 않았다.

## 왜

기존 `execution_history`는 노드가 직접 남기는 실행 기록이다. Time Travel은 이와 달리 LangGraph가 super-step마다 저장한 **State 전체 스냅샷**을 거꾸로 읽는다. 담당자가 어느 지점에서 멈췄고, 승인 뒤 어떤 값이 새로 생겼는지를 State 수준에서 추적할 수 있다.

## 변경

| 위치 | 내용 |
|---|---|
| `src/bid_review/rag/hitl_runtime.py` | `state_timeline(thread_id)`: `get_state_history`를 시간순으로 뒤집고, 직전 checkpoint의 `next`를 "이번에 끝난 노드"로 계산. 노드 한글 이름 `NODE_LABELS` |
| `src/bid_review/web/app.py` | `GET /api/runs/{run_id}/state-history`: 그 실행의 `langgraph_review.json`에 저장된 `hitl.thread_id`로 조회. 핵심정보 검토 전 실행은 404 |
| `web/src/components/StateHistory.tsx` | 접이식 패널. 펼칠 때 한 번만 불러온다. 담당자 검토 대기 단계에 배지 표시 |
| `tests/test_hitl.py`, `tests/test_app.py` | checkpoint 순서·검토 대기 1회·승인 뒤 `review_history` 변경, API 200/404 |

## 판단

- **읽기 전용으로 둔 이유:** `update_state`나 과거 checkpoint 재실행은 시연 결과를 바꿀 수 있다. 추적성을 보여주는 데는 읽기만으로 충분하다.
- **checkpoint 저장 위치:** `outputs/langgraph_checkpoints/reviews.sqlite3`(Git 제외). 새 PC에서는 웹에서 한 번 검증해야 기록이 생긴다.
