# 01. 실행 환경 및 사전 점검

> 적용 범위: VS Code 터미널에서 실행하는 **LangGraph + RAG + Human Review(HITL)** 로컬 테스트.
> 웹 화면 테스트와 `run.py` 기반 CrewAI 단독 실행은 이 문서의 주 경로가 아니다.

## 새 팀원의 최초 준비

```bash
git checkout local_test
python3.12 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env
```

- `.env`에는 각자 발급받은 `G2B_BID_NOTICE_KEY` 또는 `G2B_SERVICE_KEY`를 입력한다. 키는 Git에 올리지 않는다.
- `OPENAI_API_KEY`는 의미 임베딩 검색 또는 CrewAI live 실행까지 재현할 때 필요하다.
- 의존성 설치 후 아래 두 명령으로 기본 동작을 확인한다. 이 프로젝트의 테스트는 `pytest`가 아니라 개별 Python 스크립트 방식이다.

```bash
.venv/bin/python scripts/run_hitl_review.py --help
.venv/bin/python tests/test_document_processing.py
```

## 확인된 로컬 환경

| 항목 | 기준 |
|---|---|
| 운영체제 | macOS 로컬 개발 환경 |
| Python | 프로젝트 `.venv`의 Python 3.12 계열 |
| 주 실행 방식 | VS Code 터미널에서 `scripts/run_hitl_review.py` 실행 |
| Workflow | LangGraph State / Node / Conditional Routing / Human Review / 종료 검증 |
| RAG | 회사 자료 RAG(T2), 유사사업 검색(T3) |
| 공고 대조 | 담당자가 입력한 공고번호로 나라장터 단건·첨부정보 API 조회 |
| 입력 위치 | `data/test_cases/LT-XX/`의 RFP PDF + 공고문 PDF |
| 출력 위치 | `outputs/local_tests/LT-XX/langgraph-final/` |

## 실행 전 확인

- [ ] RFP와 공고문이 같은 사업인지 사업명·수요기관·기간·금액을 원문에서 먼저 대조했다.
- [ ] 공고번호와 차수는 **담당자가 확인해** 준비했다. 현재 프로젝트는 사업명·기관명만으로 공고번호를 자동 탐색한 기능을 검증하지 않았다.
- [ ] 입력 PDF는 `data/test_cases/LT-XX/`에 넣었다. 개인정보·민감정보·권한 문제를 확인했다.
- [ ] `.env`에 `G2B_BID_NOTICE_KEY` 또는 `G2B_SERVICE_KEY`가 설정돼 있다.
- [ ] 외부 나라장터 API에 접속 가능한 환경에서 실행한다. 네트워크가 제한되면 `ConnectionError`로 Human Review에 멈출 수 있다.
- [ ] 회사 분석/RAG에 필요한 회사 자료 경로를 확인했다. 기본 경로는 `data/company/company`다.
- [ ] 새 실행 ID와 출력 폴더가 기존 사례와 겹치지 않는다.
- [ ] 실행 전 `git rev-parse --short HEAD`를 기록한다. 현재 산출물에는 실행 Git SHA가 자동 저장되지 않는다.

## 주 실행: LangGraph 시작

아래에서 RFP·공고문 경로, 공고번호, LT 번호만 바꿔 실행한다.

```bash
.venv/bin/python scripts/run_hitl_review.py \
  --db outputs/local_tests/LT-XX/langgraph_final_checkpoints.sqlite3 \
  --output-root outputs/local_tests/LT-XX/langgraph-final \
  start \
  --thread-id ltXX-final-a \
  --rfp "data/test_cases/LT-XX/제안요청서.pdf" \
  --notice-pdf "data/test_cases/LT-XX/공고문.pdf" \
  --notice-no R26BK00000000 \
  --notice-order 000
```

정상적인 첫 실행은 대개 `paused`로 끝나며, 이는 오류가 아니라 다음 조건부 흐름이 작동한 것이다.

```text
t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review
```

`g2b_notice_lookup`은 담당자가 입력한 공고번호로 나라장터 API를 조회한다. PDF에서 자동 추출하거나 사업명·기관명으로 자동 검색한 공고번호라고 기록하면 안 된다.

## Human Review 응답 작성

`paused`가 출력되면 같은 폴더에 생성된 `response_*.json`을 연다. **이미 들어 있는 `thread_id`, `interrupt_id`는 바꾸지 않는다.**

금액 원문 확인이 요구된 경우의 예시는 다음과 같다.

```json
{
  "thread_id": "ltXX-final-a",
  "interrupt_id": "자동생성된 ID를 그대로 유지",
  "action": "approve",
  "reviewer": "로컬 테스트 담당자",
  "note": "RFP/공고문 원문에서 사업금액·기간을 확인했다. 남은 자격·증빙·일정 조건은 최종 보고서의 확인 필요 사항으로 유지한다.",
  "corrections": {},
  "confirmed_budget_krw": 0
}
```

- `confirmed_budget_krw`는 `status.json` 또는 요청 내용에서 사업금액 원문 확인이 요구될 때만 실제 원 단위 정수로 입력한다.
- 금액이 불일치하면 임의로 하나를 정답 처리하지 않는다. 확인한 원문 값, 페이지, API 값과 차이를 `note`에 남긴다.
- `approve`는 후속 분석 진행 승인일 뿐, 참가자격 충족 또는 최종 입찰 참여 승인이 아니다.
- 원문에 따라 값을 바꿔야 하면 `action: "edit"`와 근거 페이지·발췌를 사용한다. 공고번호·입력 파일 경로는 Human Review에서 수정할 수 없다.

## 재개와 완료 확인

시작 명령이 출력한 재개 명령을 그대로 사용하거나, 아래 형식으로 실행한다.

```bash
.venv/bin/python scripts/run_hitl_review.py \
  --db outputs/local_tests/LT-XX/langgraph_final_checkpoints.sqlite3 \
  --output-root outputs/local_tests/LT-XX/langgraph-final \
  resume \
  --response outputs/local_tests/LT-XX/langgraph-final/ltXX-final-a/response_자동생성ID.json
```

정상 완료 시 다음 흐름이 기록된다.

```text
human_review → t2_company_rag_retrieval → t2_company_match
→ t3_similar_projects → t23_evaluate → t4_report → t4_validate
```

확인할 파일은 다음과 같다.

| 파일 | 확인 내용 |
|---|---|
| `status.json` | `completed`, 최종 decision, G2B 조회 상태 |
| `case_identity.json` | 공고번호·입력 문서의 연결 정보 |
| `execution_history.json` | Node 실행 순서와 Conditional Routing 근거 |
| `response_*.json` | 담당자 승인/수정/확정 금액/메모 |
| `reports/*/report.md` | 팀 공유·발표용 최종 보고서 |
| `reports/*/diagnostic.md` | Human Review 사유와 검증 한계 |
| `reports/*/report_validation.json` | 구조화 값/근거 검증 결과 |
| `reports/*/agent23_evaluation.json` | T2·T3 RAG 평가 요약 |

## 산출물 보존 원칙

- 완료 사례는 위 표의 파일과 `langgraph_final_checkpoints.sqlite3`, `review_memory.sqlite3`을 보존한다.
- `debug/`, 중복 `report.json`, `report_details.json`, `state.json`, 비어 있는 `request_*.json`, `.lock` 파일은 최종 발표·팀 공유 전 정리해도 된다.
- API 실패 후 재실행한 사례는 실패 실행의 `status.json`과 `execution_history.json`도 남긴다. 실패 원인 → 조치 → 재실행 성공을 설명하는 근거가 된다.
- `outputs/`는 기본적으로 Git ignore 대상이다. 현재 LT-01~08의 선별된 최종 증빙은 예외적으로 커밋되어 있지만, 새 실행 결과는 별도 커밋(`git add -f`)하거나 팀 공유 드라이브에 보존한다.

## CrewAI 단독 실행과의 구분

`run.py --mode live`는 CrewAI Agent 1 → (2 ∥ 3) → 4 실행을 별도로 검증하는 경로다. 이 문서의 LangGraph HITL 실행과 같은 명령에서 동시에 하나의 보고서를 만드는 구조가 아니다.

- LangGraph 발표: `scripts/run_hitl_review.py`의 State·Node·Conditional Routing·Human Review·RAG를 중심으로 설명한다.
- CrewAI 발표/보조 증빙: 별도 실행 결과가 있을 때만, 같은 입력에서 별도로 검증했다고 설명한다.
