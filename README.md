# 공공 SI 입찰 참여 검토 시스템 (RAG + LangGraph)

## 1. 해결하는 업무 문제

공공 SI 사업기획 담당자는 나라장터 공고마다 입찰공고문과 제안요청서(수십~수백 쪽)를 읽고,
우리 회사(㈜아이티센엔텍)가 법적으로 참여할 수 있는지(업종 등록·기업 규모 제한·부정당제재 등),
수행할 역량이 있는지, 사업성이 있는지를 정리해 본부장 결재를 받는다. 이 일은 시간이 많이 들고,
금액·마감일·참가자격을 잘못 읽으면 참여할 수 없는 공고에 제안서를 쓰거나 참여할 공고를 놓친다.
이 시스템은 공고 문서를 원문 근거(쪽 번호)와 함께 구조화하고, 나라장터 API·문서 RAG·회사 자료 RAG로
대조해 **Go / 조건부 Go / No-Go / 보류**를 이유와 함께 제안한다. 미확인 값은 자동 확정하지 않고,
법적 참가자격과 최종 결정은 사람(담당자·본부장)이 확인한다.

## 2. 최종 Architecture

전체 Workflow는 LangGraph 하나다. 웹과 CLI는 같은 그래프(`src/bid_review/rag/workflow.py`의 `create_bid_review_graph`)를 실행한다.

```
입력: 제안요청서 PDF/HWP + 입찰공고문(선택) + 공고번호(선택)
  │
  ▼ LangGraph StateGraph (SQLite checkpointer로 중단·재개, Store로 담당자 검토 장기 메모리)
  T1 문서 추출 ─ 나라장터 공고 조회 ─ T1.5 핵심정보 검증(금액·참가자격·일정, 문서 RAG 추가 검색·재분석)
     └─ 확인 필요 → Human Review(담당자 승인·수정·반려, interrupt)
  T2 회사 자료 RAG + 역량 매칭 ─ T3 유사 과거 사업(임베딩 검색) ─ T2·T3 근거 평가
  T4 보고서(참가 조건 판정·판정 근거·RAG 근거 표) ─ 보고서 검증 ─ t4_route
     └─ 검증 실패 → 재생성 1회 / 보류·검증 보완 필요 → 최종 검토(본부장 결재, interrupt) / 확정 → 종료
  │
  ▼ 출력: 보고서(JSON·MD), 체크리스트, 실행 이력(execution_history), 웹 화면(검토·결재함)
```

| 구성 | 위치 | 역할 |
|---|---|---|
| 그래프·State·Node | `src/bid_review/rag/workflow.py` | Node 18개, 조건부 Edge 3곳(t15_route·human_review·t4_route) |
| 라우팅 규칙 | `rag/conditional_routing.py`, `rag/final_review.py` | T1.5 보완 계획, T4 이후 분기·최종 검토 |
| 문서 RAG | `rag/corpus.py`, `rag/retriever.py`, `rag/semantic.py` | 쪽 단위 청크, SQLite FTS5 + OpenAI 임베딩 |
| 회사 RAG | `rag/company_retriever.py`, `agent02_match.py` | 회사 공개자료 기록 검색 → 기술·역량 '부분 충족' 반영 |
| 유사 사업 | `rag/past_projects.py` | 과거 나라장터 RFP 164건 임베딩 검색 |
| 참가 조건 판정 | `participation.py`, `evidence_search.py`, `company_refresh.py` | 공고 참가자격 ↔ 나라장터 업체정보, 확인 필요 조건은 RAG·웹 검색 |
| 보고서 | `agent04_report.py`, `rag/report_nodes.py`, `rag/report_validation.py` | 판정·판정 근거·검증 |
| 웹 | `src/bid_review/web/`, `web/` | 공고함·검토·결재함(결재가 최종 검토 interrupt를 재개) |

규칙 상세: [docs/판정_규칙.md](docs/판정_규칙.md) · 데이터: [docs/final_project/데이터_설명.md](docs/final_project/데이터_설명.md)

## 3. LangGraph 그래프

코드에서 만든 그림이다(`python scripts/draw_langgraph.py`로 갱신, `--check`로 일치 확인). 점선은 조건부 Edge다. 같은 그림: [docs/final_project/langgraph_graph.md](docs/final_project/langgraph_graph.md)

<!-- langgraph-graph:start -->
```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	t1_extract(t1_extract)
	g2b_notice_lookup(g2b_notice_lookup)
	t15_verify(t15_verify)
	t15_route(t15_route)
	targeted_retrieval(targeted_retrieval)
	t15_reverify(t15_reverify)
	t1_reanalyze(t1_reanalyze)
	t2_company_rag_retrieval(t2_company_rag_retrieval)
	t2_company_match(t2_company_match)
	t3_similar_projects(t3_similar_projects)
	t23_evaluate(t23_evaluate)
	t4_report(t4_report)
	t4_validate(t4_validate)
	t4_route(t4_route)
	final_review(final_review)
	human_review(human_review)
	__end__([<p>__end__</p>]):::last
	__start__ --> t1_extract;
	g2b_notice_lookup --> t15_verify;
	human_review -. &nbsp;end&nbsp; .-> __end__;
	human_review -. &nbsp;reverify&nbsp; .-> t15_verify;
	human_review -. &nbsp;company_match&nbsp; .-> t2_company_rag_retrieval;
	t15_reverify --> t15_route;
	t15_route -.-> human_review;
	t15_route -. &nbsp;reanalyze&nbsp; .-> t1_reanalyze;
	t15_route -. &nbsp;company_match&nbsp; .-> t2_company_rag_retrieval;
	t15_route -. &nbsp;retrieve_more&nbsp; .-> targeted_retrieval;
	t15_verify --> t15_route;
	t1_extract --> g2b_notice_lookup;
	t1_reanalyze --> t15_verify;
	t23_evaluate --> t4_report;
	t2_company_match --> t3_similar_projects;
	t2_company_rag_retrieval --> t2_company_match;
	t3_similar_projects --> t23_evaluate;
	t4_report --> t4_validate;
	t4_route -. &nbsp;end&nbsp; .-> __end__;
	t4_route -.-> final_review;
	t4_route -. &nbsp;regenerate&nbsp; .-> t4_report;
	t4_validate --> t4_route;
	targeted_retrieval --> t15_reverify;
	final_review --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
<!-- langgraph-graph:end -->

## 4. 설치·실행

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env              # 키를 넣는다(아래 표). 키는 Git·채팅·결과물에 저장하지 않는다
.venv/bin/python scripts/setup_indexes.py   # 검색 색인 만들기(새로 clone하면 outputs/rag가 비어 있음)
```

`setup_indexes.py`가 하는 일(따로 실행해도 된다):

1. 문서 RAG 코퍼스 → 키워드(FTS5) 색인: `scripts/build_rag_corpus.py` → `scripts/build_rag_search_index.py`
2. 회사 자료 키워드 색인: `scripts/build_company_rag_index.py`
3. (OpenAI 키가 있으면) 문서 의미 검색 색인: `scripts/build_semantic_index.py`
4. (OpenAI 키가 있으면) T3 과거 사업 색인: `scripts/build_past_projects.py --index-only`(저장소의 `data/past_rfps` 164건, 나라장터 호출 없음)

검토할 RFP·공고문은 검토를 실행할 때 T1.5가 자동으로 색인에 넣는다(CLI·웹 모두). 색인이 없으면 새로 만들고, 실패하면 사유를 State(`rag_index_status`)에 남긴다.

**LangGraph CLI (한 건 검토)**

```bash
.venv/bin/python scripts/run_langgraph_review.py \
  --rfp data/test_cases/LT-01/rfp.pdf --notice-pdf data/test_cases/LT-01/notice.pdf \
  [--notice-no R26BK01762350] [--retrieval-limit 2] [--workflow-mode sequential|parallel]
```

checkpointer 없이 끝까지 실행한다(담당자 확인이 필요하면 `human_review_required`, 최종 검토가 필요하면 `final_review_required`로 끝남).
중단·재개(Human-in-the-loop)는 `scripts/run_hitl_review.py`(SQLite checkpoint)를 쓴다.

**웹**

```bash
.venv/bin/python run_web.py     # http://127.0.0.1:8000 (화면 코드가 바뀌었으면 처음 실행 때 자동 빌드, Node.js 필요)
```

공고함(나라장터 수집·규칙 필터) → 검토(그래프 실행, 핵심정보 검증 승인 = human_review 재개) → 결재함(본부장 결정 = final_review 재개).
예전 검토를 지금 규칙으로 다시 돌리기: `python scripts/rerun_reviews.py --run`.

**키(`.env`)와 동작**: `G2B_BID_NOTICE_KEY`(또는 `G2B_SERVICE_KEY`) = 나라장터, `OPENAI_API_KEY` = OpenAI

| 기능 | 키 없음 | 나라장터 키 | OpenAI 키 |
|---|---|---|---|
| 그래프 실행·Human Review·최종 검토(t4_route·final_review) | ○ | ○ | ○ |
| 이번 RFP·공고문 자동 색인, T1.5 키워드 RAG 추가 검색 | ○ | ○ | ○ |
| 참가 조건 판정(저장된 회사 정보 기준), 보고서·판정 근거 | ○ | ○ | ○ |
| 나라장터 공고 조회·정정 이력·첨부 비교, 공고 수집 | × (문서만으로 검증 → 담당자 확인이 늘어남) | ○ | — |
| 회사 정보 자동 갱신(업체·업종·부정당제재·낙찰 실적) | × (저장된 파일 사용) | ○ | — |
| 의미 검색(문서·회사 RAG) | × (키워드 검색만) | — | ○ |
| T2 회사 RAG의 '부분 충족' 반영 | × (의미 점수 없음) | — | ○ |
| T3 유사 과거 사업 | × (`unavailable`) | — | ○ (과거 사업 색인 필요) |
| 확인 필요 조건 웹 검색, live 브리핑 | × | — | ○ |

키 없이 LT-01~08을 실행한 결과(추가 검색·t4_route 분기)는 `docs/final_project/local_test/03_test_results.md`에 있다.

## 5. State 주요 필드와 Conditional Routing

| State 필드 | 내용 |
|---|---|
| `rfp`, `notice_pdf_analysis` | T1 구조화 결과(제안요청서·입찰공고문), 쪽 번호 근거 포함 |
| `g2b_notice_lookup` | 나라장터 공고·첨부·정정 이력 |
| `verification`, `routing_plan`, `retrieval_round`, `t15_retrieval_log` | T1.5 검증 결과, 다음 단계 계획(`deferred_manual` 포함), 추가 검색 회차 기록 |
| `review_history`, `review_decision` | Human Review 감사 기록 |
| `company_evidence_candidates`, `capability` | T2 회사 RAG 후보, 요구사항별 매칭(`rag_effect`) |
| `similar_projects`, `t3_query` | T3 유사 과거 사업 |
| `agent23_evaluation` | T2·T3 근거 평가(needs_review 항목) |
| `report`, `report_details.rag_usage`, `report_validation`, `report_attempts` | T4 보고서, RAG 근거 → 판단 반영 표, 검증, 재생성 횟수 |
| `routing_plan_after_report`, `final_decision`, `final_review_history` | T4 이후 분기, 사람이 정한 최종 결정 |
| `execution_history`, `routing_reasons`, `decision` | Node 실행 순서·분기 사유·처리 상태 |

| 분기 Node | 조건 | 다음 Node |
|---|---|---|
| `t15_route` | 공고 식별 충돌·문서 간 충돌 | `human_review` (즉시) |
| | 금액·날짜 해석 오류, 재분석 0회 | `t1_reanalyze` → `t15_verify` |
| | 원문 근거 부족, 검색 한도 남음 | `targeted_retrieval` → `t15_reverify` → `t15_route` |
| | 보완 후에도 미확인(담당자 판단 항목은 `deferred_manual`로 함께) | `human_review` |
| | 검증 완료 또는 담당자 승인 | `t2_company_rag_retrieval` |
| `human_review` | 승인 / 수정 / 반려 | T2 / `t15_verify` 재검증 / 종료 |
| `t4_route` | 보고서 검증 failed, 재생성 0회 | `t4_report` (1회 재생성) |
| | 재생성 후에도 failed | `final_review` |
| | 판정 보류 / 검증 needs_review / T2·T3 평가 확인 항목 | `final_review` |
| | 판정 확정(Go·조건부 Go·No-Go) + 검증 passed | 종료 |
| `final_review` | 본부장 approve / override / reject (`final_decision` 기록) | 종료 |

## 6. 보조/이전 경로: CrewAI

LangGraph 이전에 만든 CrewAI 4-Agent 파이프라인(`run.py`, `src/bid_review/crew.py`)은 보조 경로로 남겨 두었다.
최종 시스템의 판정·흐름은 LangGraph가 맡는다.

- LangGraph 안에서의 CrewAI: 그래프 Node 안에서는 CrewAI Agent를 실행하지 않는다(`BidReviewCrew._load_profile`로 회사 JSON을 읽는 도우미만 쓴다).
  웹 live 모드에서는 그래프가 T4까지 끝난 뒤 `langgraph_job.write_artifacts`가 `BidReviewCrew().brief`를 호출해, 검증된 결과 요약으로 참고 브리핑을 붙인다(판정은 바꾸지 않음).
- 단독 실행: `.venv/bin/python run.py --mode offline --save-intermediate`(키 없음) / `--mode live`(`OPENAI_API_KEY` 필요). 입력은 `data/input`의 PDF와 `data/company/company`.
- 이전 변경 기록: [docs/변경사항_2026-10-27.md](docs/변경사항_2026-10-27.md), 웹 기능 정리: [WEB_README.md](WEB_README.md)
- 팀 로컬 재현 문서(모두 `data` 브랜치 기준): [실행 환경](docs/final_project/local_test/01_environment.md) · [팀 실행 안내](docs/final_project/local_test/06_team_runbook.md) · [테스트 결과](docs/final_project/local_test/03_test_results.md)

> `outputs/` 아래 실행 결과와 SQLite 체크포인트 DB는 Git ignore 대상이다. 기존 실행을 이어받으려면 그 PC의 DB가 필요하다.

## 설정 파일 (YAML)

Agent 프롬프트·회사 정책·판단 키워드는 코드가 아니라 `config/`의 YAML에서 관리합니다.

| 파일 | 내용 |
|---|---|
| `config/agents.yaml` (신규) | Agent 4개의 role·goal·backstory |
| `config/tasks.yaml` (신규) | Task 4개의 지시문·기대 출력 |
| `config/policy.yaml` (신규) | 분석 대상 법인(㈜아이티센엔텍), 나라장터 검색어, 공통 검토 원칙 9개, 샘플 데이터 안내문 |
| `config/checklist.yaml` (신규) | Go/No-Go 체크리스트 (참가 가능 4항목 + 점수 5항목, 해설은 `docs/go_no_go_checklist.md`) |
| `config/settings.yaml` (항목 추가) | 금액 기준, 요구사항 분류 키워드, 참가자격·인력·제출 용어, 실적 판단 용어, 점수 가중치, PDF 근거 한도, 나라장터 API 설정 |

### 코드 쪽 변경

- `crew.py`: Agent·Task 프롬프트 문자열(77줄)을 `agents.yaml`·`tasks.yaml` 참조로 교체
- `policy.py`, `agent01_rfp.py`, `agent02_match.py`, `agent04_report.py`: 상수 이름은 유지하고 값만 YAML에서 읽음 (다른 코드는 변경 없음)
- 정규식(요구사항 ID·날짜)과 상태값(`충족`/`부분 충족` 등), Task 이름, 산출물 경로는 Pydantic 모델·코드 로직과 직접 연결되어 있어 코드에 유지

### 전환 검증

- YAML에서 만든 프롬프트 8종(Agent 4 + Task 4)이 기존 코드 문자열과 글자 단위로 동일
- 키워드·정책 상수 값 동일
- offline 재실행 결과 21개 파일이 타임스탬프 외 차이 0개
- live 모드는 재실행하지 않았으나, live가 쓰는 프롬프트는 위와 같이 동일

### YAML을 고칠 때

- `agents.yaml`·`tasks.yaml`의 `$target_legal_entity`, `$common_agent_rules`, `$g2b_search_terms`는 `policy.yaml` 값으로 채워집니다.
- `{notice_summary}`, `{rfp_summary}`, `{company_summary}`, `{market_summary}`는 CrewAI가 실행 시 채우는 입력이므로 지우지 않습니다.
- 수정 후 `python tests/test_config.py`로 변수명 오타·누락 입력을 확인합니다 (`config OK`가 나오면 정상).
- `rfp` 키워드는 항상 기본 `config/settings.yaml`에서 읽습니다. 다른 설정 파일 경로를 지정해도 키워드는 바뀌지 않습니다.

## Go/No-Go 체크리스트

- 해설: [docs/go_no_go_checklist.md](docs/go_no_go_checklist.md) / 설정: `config/checklist.yaml`
- 근거: 나라장터 3년치 용역 낙찰 351,025건 중 아이티센 그룹 낙찰 93건 (`data/market/itcen_group_awards_3y.json`)
- 재수집: `.venv/bin/python scripts/collect_g2b_awards.py` (`.env`의 `G2B_SERVICE_KEY` 필요, 약 20분)
