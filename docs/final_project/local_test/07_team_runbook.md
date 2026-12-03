# 07. 팀 공용 로컬 실행 안내 (LT-01)

## 먼저 알아둘 점

- 소스코드·입력 PDF·이 문서는 Git으로 공유한다. `outputs/`는 Git에서 제외되므로 실행 결과와 장기 메모리 SQLite DB는 **각 PC에만** 남는다.
- 따라서 발표용 장기 메모리 시연은 한 명의 데모 담당 PC에서 아래 A → B 순서로 실행한다.
- 같은 PC·같은 체크포인트 DB는 한 번에 한 명만 실행한다. 다른 터미널에서 동시에 시작하지 않는다.
- `run.py --mode live`는 OpenAI/CrewAI 비용이 발생한다. 실행 전 `.env`의 `OPENAI_API_KEY`를 확인한다. 키를 채팅·Git·결과 파일에 넣지 않는다.

## 0. 공통 사전 점검

```bash
.venv/bin/python --version
.venv/bin/python scripts/run_hitl_review.py --help
```

RAG 색인이 없는 새 PC라면 한 번만 만든다.

```bash
.venv/bin/python scripts/setup_rag.py
```

## 1. LangGraph + RAG + Conditional Routing (API 비용 없음)

LT-01의 RFP와 공고문을 넣고, Human Review가 실제로 열리는지 확인한다.

```bash
.venv/bin/python scripts/run_hitl_review.py \
  --db outputs/local_tests/LT-01/langgraph_checkpoints.sqlite3 \
  --output-root outputs/local_tests/LT-01/hitl \
  start --thread-id lt01-memory-a \
  --rfp "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 제안요청서(2026.02.09)_수정본.pdf" \
  --notice-pdf "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 입찰공고(2026.02.09)_수정본.pdf" \
  --company data/company/company --retrieval-limit 2
```

정상이라면 `상태: paused`와 응답 JSON 경로가 출력된다. 해당 `response_*.json`을 열어 아래처럼 채운다. `budget_confirmation_required`가 `true`인 경우에는 문서에서 확인한 금액도 입력한다.

```json
{
  "action": "approve",
  "reviewer": "담당자 이름",
  "note": "문서 대조 완료. 자격·실적 증빙은 후속 확인 대상으로 유지한다.",
  "corrections": {},
  "confirmed_budget_krw": 219000000
}
```

출력된 재개 명령을 그대로 실행한다. 완료 상태의 `status.json`에서 다음 노드를 확인한다.

```text
t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review
→ t2_company_rag_retrieval → t2_company_match → t3_similar_projects
→ t23_evaluate → t4_report → t4_validate
```

## 2. 장기 메모리 A → B 검증

1에서 **시뮬레이션 승인**한 A 실행과 **같은 DB**를 사용하되, 다른 `thread-id`로 B 실행을 시작한다.

```bash
.venv/bin/python scripts/run_hitl_review.py \
  --db outputs/local_tests/LT-01/langgraph_checkpoints.sqlite3 \
  --output-root outputs/local_tests/LT-01/hitl \
  start --thread-id lt01-memory-b \
  --rfp "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 제안요청서(2026.02.09)_수정본.pdf" \
  --notice-pdf "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 입찰공고(2026.02.09)_수정본.pdf" \
  --company data/company/company --retrieval-limit 2

.venv/bin/python scripts/run_hitl_review.py \
  --db outputs/local_tests/LT-01/langgraph_checkpoints.sqlite3 \
  memory --buyer 동덕여자대학교
```

B의 `request_*.json`의 `value.past_reviews`에 A의 메모가 한 건 나타나면 연결 검증 성공이다. 이 메모는 참고용일 뿐, B의 자동 Go/No-Go 판정을 바꾸지 않는다. 실제 발표에서는 실제 담당자가 작성한 메모를 사용하거나, 시뮬레이션임을 명시한다.

## 3. CrewAI 실제 LLM 실행 (비용 발생)

LangGraph 검증과 별도로 CrewAI Agent 1 → (2 ∥ 3) → 4의 실제 LLM 실행을 남길 때 사용한다. 아래 공고번호는 제공된 엑셀에서 사람이 확인해 입력한 값이며, 현재 시스템이 사업명·기관명으로 자동 발견한 값이 아니다.

```bash
.venv/bin/python run.py \
  --rfp "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 제안요청서(2026.02.09)_수정본.pdf" \
  --notice-pdf "data/test_cases/LT-01/[혁신지원사업]동덕 정보시스템 통합유지보수 입찰공고(2026.02.09)_수정본.pdf" \
  --notice-no R26BK01329775 --notice-order 000 \
  --mode live --save-intermediate \
  --output outputs/local_tests/LT-01/crew-live
```

완료 뒤 `crew_execution_manifest.json`의 `llm_tasks_executed: true`와 `debug/agent_01_*`~`agent_04_*`를 확인한다. API 키·네트워크가 없으면 먼저 `--mode offline`으로 PDF 추출과 파일 경로만 확인한다.

## 발표 기록 원칙

- LangGraph/RAG와 CrewAI는 현재 서로 다른 실행 진입점이다. 결과를 하나의 “동시 실행”으로 표현하지 말고, 같은 LT-01에서 각각 검증한 결과라고 명확히 설명한다.
- 의미 검색이 API 연결 실패로 키워드 RAG로 대체된 경우, 키워드 검색 결과와 그 한계를 함께 기록한다.
- 실행 결과는 `03_test_results.md`, 장기 메모리 결과는 `04_long_term_memory.md`에 실제로 확인한 내용만 추가한다.
