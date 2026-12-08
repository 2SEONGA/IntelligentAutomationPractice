# 공공 SI 입찰 참여 검토 시스템 (RAG + LangGraph)

이 문서 하나로 **무엇을 하는 프로그램인지 → 설치 → 실행 → 화면 사용법 → 내부 구조**를 순서대로 볼 수 있다.
(예전의 `WEB_README.md`, `실행안내.md` 내용을 이 문서로 합쳤다.)

## 목차

1. [해결하는 업무 문제](#1-해결하는-업무-문제)
2. [빠른 시작](#2-빠른-시작)
3. [API 키(.env)와 키별 동작](#3-api-키env와-키별-동작)
4. [실행 방법](#4-실행-방법)
5. [웹 화면 사용법](#5-웹-화면-사용법)
6. [전체 구조(Architecture)](#6-전체-구조architecture)
7. [LangGraph 그래프](#7-langgraph-그래프)
8. [State 주요 필드와 Conditional Routing](#8-state-주요-필드와-conditional-routing)
9. [설정 파일(YAML)](#9-설정-파일yaml)
10. [폴더 구조와 저장 위치](#10-폴더-구조와-저장-위치)
11. [테스트](#11-테스트)
12. [보안·운영 장치와 알려진 한계](#12-보안운영-장치와-알려진-한계)
13. [관련 문서](#13-관련-문서)

---

## 1. 해결하는 업무 문제

공공 SI 사업기획 담당자는 나라장터 공고마다 입찰공고문과 제안요청서(수십~수백 쪽)를 읽고 세 가지를 정리해 본부장 결재를 받는다.

- 우리 회사(㈜아이티센엔텍)가 법적으로 참여할 수 있는가? (업종 등록·기업 규모 제한·부정당제재 등)
- 수행할 역량이 있는가?
- 사업성이 있는가?

이 일은 시간이 많이 든다. 또 금액·마감일·참가자격을 잘못 읽으면 참여할 수 없는 공고에 제안서를 쓰거나, 참여할 공고를 놓친다.

이 시스템은 다음과 같이 동작한다.

1. 공고 문서를 원문 근거(쪽 번호)와 함께 구조화한다.
2. 나라장터 API, 문서 RAG, 회사 자료 RAG로 대조한다.
3. **Go / 조건부 Go / No-Go / 보류**를 이유와 함께 제안한다.

확인되지 않은 값은 자동으로 확정하지 않는다. 법적 참가자격과 최종 결정은 사람(담당자·본부장)이 확인한다.

---

## 2. 빠른 시작

### 2-1. 설치 (처음 한 번)

Python 3.12를 권장한다(3.11~3.13 대상, Windows·Python 3.12에서 검증). 웹 화면을 쓰려면 Node.js 20.19 이상도 필요하다.

**Windows (PowerShell)**

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
# Python을 못 찾으면: ... -File .\setup.ps1 -PythonPath "C:\Python312\python.exe"
```

`setup.ps1`이 하는 일은 다음과 같다.

- `.venv`를 만든다.
- 3.12면 `requirements-windows-py312.txt`의 검증된 버전을 설치한다.
- `pip install -e .`로 프로젝트를 연결한다.
- `.env`가 없을 때만 `.env.example`을 복사한다(이미 있는 `.env`는 덮어쓰지 않는다).

**macOS / Linux**

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env
```

### 2-2. `.env`에 키 넣기

`.env`를 열어 키를 넣는다. 키별 역할은 [3장](#3-api-키env와-키별-동작)에 있다. 키가 없어도 프로그램은 돌아가지만, 일부 기능이 꺼진다.
**`.env`는 Git·채팅·결과물에 절대 올리지 않는다**(`.gitignore`에 등록되어 있다).

### 2-3. 검색 색인 만들기 (새로 clone했을 때 한 번)

`outputs/rag`의 검색 색인은 Git에 올리지 않는다. 그래서 새로 받은 PC에서는 한 번 만들어야 한다.

```bash
.venv/bin/python scripts/setup_indexes.py              # macOS
.\.venv\Scripts\python.exe scripts\setup_indexes.py    # Windows
```

`setup_indexes.py`가 차례로 하는 일은 다음과 같다(각 단계는 따로 실행해도 된다).

| 단계 | 내용 | 따로 실행할 때 | 키 |
|---|---|---|---|
| 1 | 문서 RAG 코퍼스 → 키워드(FTS5) 색인 | `scripts/setup_rag.py` (= `build_rag_corpus.py` → `build_rag_search_index.py`) | 없음 |
| 2 | 회사 자료 키워드 색인 | `scripts/build_company_rag_index.py` | 없음 |
| 3 | 문서 의미 검색 색인 | `scripts/setup_rag.py --semantic` (= `build_semantic_index.py`) | OpenAI |
| 4 | T3 과거 사업 색인(`data/past_rfps` 원본 사용, 나라장터 호출 없음) | `scripts/build_past_projects.py --index-only` | OpenAI |

3·4단계는 OpenAI 임베딩 API를 쓰므로 사용량만큼 소액 비용이 든다.

검토할 RFP·공고문은 검토를 실행할 때 T1.5가 자동으로 색인에 넣는다(CLI·웹 모두). 그래서 새 문서를 넣을 때마다 위 스크립트를 다시 돌릴 필요는 없다.
색인이 없으면 새로 만들고, 실패하면 그 사유를 State(`rag_index_status`)에 남긴다.

### 2-4. 웹 실행

```bash
.venv/bin/python run_web.py              # macOS
.\.venv\Scripts\python.exe run_web.py    # Windows
```

브라우저에서 **http://127.0.0.1:8000** 이 자동으로 열린다(주소·포트는 고정). 끝낼 때는 터미널에서 `Ctrl+C`를 누른다.

- 처음 실행하거나 화면 코드(`web/src`)가 빌드 결과보다 새로우면 자동으로 `npm install`·`npm run build`를 한다. 그래서 **Node.js 20.19 이상과 `npm`**이 필요하다.
- 직접 빌드하려면 `cd web && npm install && npm run build`를 실행한다.
- 화면을 고치면서 바로 확인하려면 터미널 두 개를 쓴다. 하나는 `run_web.py`(API 서버, 8000), 다른 하나는 `cd web && npm run dev`(Vite 개발 서버). 개발 서버는 `/api` 요청을 8000으로 넘긴다.
- 키가 없어도 웹은 뜬다. 공고 수집·의미 검색처럼 키가 필요한 기능만 꺼진다([3장](#3-api-키env와-키별-동작)).

---

## 3. API 키(.env)와 키별 동작

| 키 | 어디 키인가 | 용도 |
|---|---|---|
| `OPENAI_API_KEY` | OpenAI | 임베딩(의미 검색), T3 재정렬·검색어 생성, live 모드 CrewAI 브리핑, 웹 검색 |
| `G2B_BID_NOTICE_KEY` | 공공데이터포털 "조달청_나라장터 **입찰공고정보서비스**" | 공고 수집·공고 조회·첨부·정정 이력, T3 과거 사업 확장 |
| `G2B_SERVICE_KEY` | 공공데이터포털 "조달청_나라장터 **낙찰정보서비스**" | 낙찰 정보(시장 참고), `collect_g2b_awards.py` |

- `G2B_BID_NOTICE_KEY`가 비어 있으면 `G2B_SERVICE_KEY`로 대신 시도한다. 두 서비스가 다르기 때문에 각각 활용 신청한 키를 넣는 것이 맞다.
- 키 값은 화면·로그·응답 어디에도 나오지 않는다(실행 로그에서 `***`로 가린다).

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
| T3 과거 사업 자동 확장(웹 실행) | × | ○ | ○ (둘 다 필요) |
| 확인 필요 조건 웹 검색, live 브리핑 | × | — | ○ |

키 없이 LT-01~08을 실행한 결과(추가 검색·t4_route 분기)는 [docs/final_project/local_test/03_test_results.md](docs/final_project/local_test/03_test_results.md)에 있다.
조건 없는 Go 경로를 확인한 합성 사례 LT-09의 실행 조건·결과·재실행 방법은 [data/test_cases/LT-09/README.md](data/test_cases/LT-09/README.md)에 있다.

---

## 4. 실행 방법

실행 방법은 네 가지다. 그중 **웹과 LangGraph CLI가 최종 시스템**이다. 둘 다 같은 그래프(`src/bid_review/rag/workflow.py`의 `create_bid_review_graph`)를 실행한다.

| 방법 | 명령 | 언제 쓰나 |
|---|---|---|
| 웹 | `run_web.py` | 공고 수집부터 결재까지 화면에서 처리(시연·실사용) |
| LangGraph CLI | `scripts/run_langgraph_review.py` | 한 건을 터미널에서 끝까지 실행 |
| HITL CLI | `scripts/run_hitl_review.py` | 중단(담당자 확인)·재개를 터미널에서 실행 |
| CrewAI(이전 경로) | `run.py` | LangGraph 이전 4-Agent 파이프라인, 보조용 |

### 4-1. LangGraph CLI (한 건 검토)

```bash
.venv/bin/python scripts/run_langgraph_review.py \
  --rfp data/test_cases/LT-01/rfp.pdf --notice-pdf data/test_cases/LT-01/notice.pdf \
  [--notice-no R26BK01762350] [--retrieval-limit 2] [--workflow-mode sequential|parallel]
```

checkpointer 없이 끝까지 실행한다. 담당자 확인이 필요하면 `human_review_required`, 최종 검토가 필요하면 `final_review_required`로 끝난다.
그 밖의 옵션: `--company`(회사 JSON, 기본 `data/company/company`), `--notice-order`(공고 차수), `--output`(전체 State JSON 저장 경로).
중단·재개(Human-in-the-loop)는 [4-2](#4-2-hitl-cli-중단재개)의 `scripts/run_hitl_review.py`(SQLite checkpoint)를 쓴다.

예전 검토를 지금 규칙으로 다시 돌리려면 다음을 실행한다.

```bash
.venv/bin/python scripts/rerun_reviews.py          # 대상만 보여 줌
.venv/bin/python scripts/rerun_reviews.py --run    # 실제로 다시 실행
```

### 4-2. HITL CLI (중단·재개)

웹 없이 터미널에서 담당자 확인(T1.5 `human_review`)과 최종 검토(`final_review`)를 거쳐 끝까지 진행한다. 상태는 SQLite 체크포인트(기본 `outputs/langgraph_checkpoints/reviews.sqlite3`)에 저장되고, 결과는 `outputs/hitl/<thread_id>/`에 쌓인다.

```bash
# 1) 시작 — 멈추면 '응답 파일'과 '재개 명령'을 출력한다
.venv/bin/python scripts/run_hitl_review.py start \
  --rfp data/test_cases/LT-09/rfp.pdf --notice-pdf data/test_cases/LT-09/notice.pdf --thread-id lt09-demo-01

# 2) 출력된 response_<id>.json을 열어 채운 뒤, 출력된 재개 명령을 그대로 실행한다
.venv/bin/python scripts/run_hitl_review.py resume --response outputs/hitl/lt09-demo-01/response_<id>.json

# 상태 확인 / 같은 수요기관의 예전 담당자 메모 조회
.venv/bin/python scripts/run_hitl_review.py status --thread-id lt09-demo-01
.venv/bin/python scripts/run_hitl_review.py memory --buyer "동덕여자대학교"
```

Windows는 `.venv/bin/python` 대신 `.\.venv\Scripts\python.exe`, 줄 바꿈 `\` 대신 한 줄로 쓴다. `--db`·`--output-root`를 바꿨다면 재개할 때도 같은 값을 쓴다. 같은 `--thread-id`로 다시 시작하지 말고 새 ID를 쓴다.

| 멈춘 지점 | `action` | 함께 쓰는 항목 |
|---|---|---|
| T1.5 담당자 확인(`human_review`) | `approve` / `edit` / `reject` | `reviewer`·`note` 필수. `edit`이면 `corrections`(수정할 값), 사업금액 원문 확인을 요청받았으면 `approve`와 함께 `confirmed_budget_krw`(숫자, 원) |
| 최종 검토(`final_review`) | `approve` / `override` / `reject` | `reviewer`·`note` 필수. `override`이면 `final_decision`(Go / 조건부 Go / No-Go / 보류) |

### 4-3. CrewAI 경로 (`run.py`, 보조)

LangGraph 이전에 만든 CrewAI 4-Agent 파이프라인(Agent 1 → Agent 2·3 병렬 → Agent 4)이다. 최종 판정·흐름은 LangGraph가 맡는다.

```powershell
# 규칙 기반, API 키 불필요
.\.venv\Scripts\python.exe run.py --mode offline --output outputs/offline --verbose --save-intermediate
# 실제 CrewAI Agent 실행 (OPENAI_API_KEY 필요, 비용 발생)
.\.venv\Scripts\python.exe run.py --mode live --output outputs/live --trace --save-intermediate
```

- 단일 PDF는 `--rfp "data/input/파일명.pdf"`를 붙인다. 회사 정보는 기본으로 `data/company/company`를 쓴다.
- 나라장터 시장 조회는 기본으로 꺼져 있다. 공고문 PDF와 `G2B_SERVICE_KEY`가 있을 때만 `--notice-pdf "공고문.pdf" --allow-market-api`로 명시적으로 켠다.
- `MODEL` 기본값은 `openai/gpt-4.1-mini`이다.

LangGraph 안에서 CrewAI를 쓰는 곳은 다음과 같다.

- 그래프 Node 안에서는 CrewAI Agent를 실행하지 않는다. `BidReviewCrew._load_profile`로 회사 JSON을 읽는 도우미만 쓴다.
- 웹 live 모드에서는 그래프가 T4까지 끝난 뒤 `langgraph_job.write_artifacts`가 `BidReviewCrew().brief`를 호출해 참고 브리핑을 붙인다. 이 브리핑은 판정을 바꾸지 않는다.

### 4-4. VS Code에서 실행

1. **파일 → 폴더 열기**로 이 저장소 폴더를 연다.
2. `Ctrl+Shift+P` → **Python: Select Interpreter** → `.venv\Scripts\python.exe`를 고른다.
3. **실행 및 디버그**에서 실행 설정을 골라 F5를 누른다(`.vscode/launch.json`).
   - **1번**: `run.py` offline, 키 불필요
   - **2번**: `run.py` live, OpenAI 키 필요
4. 디버거 없이 실행하려면 **터미널 → 작업 실행**을 쓴다(`.vscode/tasks.json`: "처음 설치", "PDF 3개 검사").
5. VS Code 설정은 CrewAI 경로용이다. 최종 시스템(웹·LangGraph)은 VS Code 터미널에서 [2-4](#2-4-웹-실행)·[4-1](#4-1-langgraph-cli-한-건-검토)·[4-2](#4-2-hitl-cli-중단재개)의 명령으로 실행한다.

### 4-5. 보고서 해석 시 주의

- 공고문 없이 RFP만 넣으면 확인할 수 없는 항목이 남아 최종 권고가 **보류**가 될 수 있다. 실행 실패가 아니다.
- 금액 기준 미달은 내부 사업 검토 사유일 뿐이다. 법적 참가자격 미충족과는 다르며, 전략적 예외는 본부장이 재검토한다.
- 규모 기준 충족만으로 Go가 되지는 않는다. 참가자격·기술·인력·원본 증빙은 따로 확인한다.
- 보고서의 AI 권고는 확정 결정이 아니다. 최종 판단은 사업본부장이 한다.

---

## 5. 웹 화면 사용법

### 5-1. 역할과 권한

앱을 열면 시작 화면에서 역할을 고른다. 고른 역할은 그 탭을 닫을 때까지 유지되며, 상단 오른쪽 **역할 변경**으로 다시 고를 수 있다.

| 동작 | 사업기획 담당자 | 사업본부장 |
|---|:-:|:-:|
| 공고 수집, 확인 필요 공고 포함/제외, 검토 시작, 전체 검토 시작, PDF 업로드 | ✓ | |
| 핵심정보 검증 승인·수정·반려(Human Review) | ✓ | |
| 체크리스트 수정, 결재 올리기·다시 올리기, 다시 실행 | ✓ | |
| Go / 보류 / No-Go 결정, 반려(최종 검토) | | ✓ |
| 판단 기준 세트 만들기·고치기·지우기 | ✓ | ✓ |
| 적용할 판단 기준 고르기 | | ✓ |

화면 버튼과 서버 API가 같은 권한표를 쓴다. 요청마다 `X-Role` 헤더를 보내고, 맞지 않으면 서버가 403으로 막는다.
지금은 보안 인증이 아니라 역할 구분이다. 실제 운영에서는 시작 화면을 사내 계정 로그인으로 바꾼다.

### 5-2. 메뉴

왼쪽 메뉴는 대시보드 · 공고함 · 검토 · 결재함 · 의사결정 이력 · 판단 기준이다. 모든 화면에 주소가 있어(예: `#/notices`, `#/run/<id>`) 새로고침·뒤로가기·링크 공유가 된다.

| 메뉴 | 하는 일 |
|---|---|
| **대시보드** | 수집 → 필터 → 검토 → 결재 → 결정 현황, AI 권고 분포, 본부장 결정 일치율, 결재 대기·마감 임박 목록 |
| **공고함** | **지금 수집**(최근 7일/30일) → 규칙 필터로 **검토 대상 / 담당자 확인 필요 / 제외** 분류. 아래 표 참고 |
| **검토** | 진행 화면(단계 실시간 표시), 결과 화면, 지난 검토 목록(웹·CLI 결과 모두) |
| **결재함** | 담당자: 보완 요청(반려된 건) / 본부장: 결재 대기 건 |
| **의사결정 이력** | 본부장 결정·사유·반려 횟수, AI 권고와 다른 결정 표시 |
| **판단 기준** | 공고 필터 규칙, Go/No-Go 체크리스트(K1~K4, S1~S5), 근거 데이터와 한계. 기준 세트 복제·저장·적용 |

공고함의 주요 기능은 다음과 같다.

| 기능 | 내용 |
|---|---|
| 규칙 필터 | 40억 이상, ICT 분야, 마감 전, 수의계약 제외. 제한경쟁·지역제한처럼 원문 확인이 필요한 공고는 "담당자 확인 필요"로 간다 |
| 확인 필요 공고 처리 | 사유를 적고 포함/제외한다 |
| **검토 시작** | 나라장터 첨부에서 공고문·RFP를 받아 바로 실행한다. RFP가 HWP뿐이면 PDF 업로드 화면으로 넘어간다 |
| **전체 검토 시작** | 검토 대상을 마감 순으로 한 건씩 실행한다. 중지 버튼이 있다 |
| **＋ PDF로 새 검토** | 수집되지 않은 공고도 RFP(필수)와 공고문(선택)을 올려 검토한다 |

결과 화면의 탭은 요약 · 핵심정보 검증 · RFP 분석 · 역량 매칭 · 유사 사업·낙찰 · Go/No-Go 체크리스트이다.
근거 쪽 번호를 누르면 원문 PDF가 해당 쪽으로 열린다. 보고서 MD·JSON과 체크리스트 결과를 내려받을 수 있다.

**판단 기준 세트**

- "기본" 세트는 `config/notice_filter.yaml` + `config/checklist.yaml`이며 화면에서 고칠 수 없다.
- 기본 세트를 복제해 새 세트를 만든다. 금액 하한, 마감 경고 일수, 분야 키워드, 계약방식, S2 키워드, S3 핵심 기관, 점수 구간을 고칠 수 있다.
- 본부장이 **이 기준 적용**으로 고른 세트 하나가 이후 수집과 새 검토에 쓰인다. 검토를 시작할 때 그 시점 기준을 건 폴더에 저장하므로, 나중에 기준을 바꿔도 이미 판정한 건은 그대로다.

### 5-3. 업무 흐름

1. **담당자 — 공고함**: 지금 수집 → 규칙 필터 결과 확인 → 확인 필요 공고 포함/제외
2. **담당자 — 검토 시작**: LangGraph 실행. 첨부를 자동으로 받고, RFP가 HWP면 PDF를 업로드한다
3. **담당자 — 핵심정보 검증**: T1.5가 확인을 요청하면 승인·수정·반려한다(`human_review` 재개)
4. **담당자 — 결과 화면**: 체크리스트를 확인·수정하고 **결재 올리기**. 결재 대기 중에는 체크리스트가 잠긴다
5. **본부장 — 결재함**: **결정**(Go/보류/No-Go, 사유 필수, `final_review` 재개) 또는 **반려**(사유 + 수기 보완/재실행)
6. **담당자 — 보완 요청**: 체크리스트를 고쳐 다시 올리거나, 다시 실행한다
7. 결정은 **의사결정 이력**과 **대시보드**에 쌓인다

결재 상태는 "검토 완료 → 결재 대기 → 결정 완료" 순서로 바뀐다. 반려되면 보완 요청을 거쳐 다시 결재 대기가 된다.

실행 방식은 두 가지다.

- **offline**: 규칙 기반, 무료
- **live**: offline 결과에 CrewAI + OpenAI 브리핑을 더한다. 비용이 들어 화면에 경고가 뜬다

웹 실행은 T1.5 색인 자동 추가와 T3 과거 사업 자동 확장(`grow_indexes`)을 켠다.

---

## 6. 전체 구조(Architecture)

전체 Workflow는 LangGraph 하나다.

```
입력: 제안요청서 PDF/HWP + 입찰공고문(선택) + 공고번호(선택)
  │
  ▼ LangGraph StateGraph (SQLite checkpointer로 중단·재개, Store로 담당자 검토 장기 메모리)
  T1 문서 추출 ─ 나라장터 공고 조회 ─ T1.5 핵심정보 검증(금액·참가자격·일정, 문서 RAG 추가 검색·재분석)
     └─ 확인 필요 → Human Review(담당자 승인·수정·반려, interrupt)
  T2 회사 자료 RAG + 역량 매칭 ─ T3 유사 과거 사업(임베딩 검색 + LLM 재정렬) ─ T2·T3 근거 평가
  T4 보고서(참가 조건 판정·판정 근거·RAG 근거 표) ─ 보고서 검증 ─ t4_route
     └─ 검증 실패 → 재생성 1회 / 보류·검증 보완 필요 → 최종 검토(본부장 결재, interrupt) / 확정 → 종료
  │
  ▼ 출력: 보고서(JSON·MD), 체크리스트, 실행 이력(execution_history), 웹 화면(검토·결재함)
```

| 구성 | 위치 | 역할 |
|---|---|---|
| 그래프·State·Node | `src/bid_review/rag/workflow.py` | Node·조건부 Edge(t15_route·human_review·t4_route) |
| 라우팅 규칙 | `rag/conditional_routing.py`, `rag/final_review.py` | T1.5 보완 계획, T4 이후 분기·최종 검토 |
| 문서 RAG | `rag/corpus.py`, `rag/retriever.py`, `rag/semantic.py`, `rag/live_index.py` | 쪽 단위 청크, SQLite FTS5 + OpenAI 임베딩, 실행 중 새 문서 자동 색인 |
| 회사 RAG | `rag/company_retriever.py`, `agent02_match.py` | 회사 공개자료 검색 → 기술·역량 '부분 충족' 반영 |
| 유사 사업 | `rag/past_projects.py`, `rag/t3_rerank.py`, `rag/past_project_expansion.py` | 과거 나라장터 RFP 임베딩 검색(임계값 0.70), LLM 재정렬, 부족할 때 자동 확장 |
| 참가 조건 판정 | `participation.py`, `evidence_search.py`, `company_refresh.py` | 공고 참가자격 ↔ 나라장터 업체정보, 확인 필요 조건은 RAG·웹 검색 |
| 보고서 | `agent04_report.py`, `rag/report_nodes.py`, `rag/report_validation.py` | 판정·판정 근거·검증 |
| 웹 백엔드 | `src/bid_review/web/` | FastAPI, 권한, 검토 실행(`langgraph_job.py`), 결재·결정 저장 |
| 웹 화면 | `web/` | React + Vite + TypeScript, Montage 디자인 시스템 |

규칙 상세: [docs/판정_규칙.md](docs/판정_규칙.md) · 데이터 설명: [데이터_설명.md](데이터_설명.md)

---

## 7. LangGraph 그래프

아래 그림은 코드에서 자동으로 만든 것이다. `python scripts/draw_langgraph.py`로 갱신하고, `--check`로 코드와 일치하는지 확인한다. 점선은 조건부 Edge다.
같은 그림이 [docs/final_project/langgraph_graph.md](docs/final_project/langgraph_graph.md)에도 있다.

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

---

## 8. State 주요 필드와 Conditional Routing

| State 필드 | 내용 |
|---|---|
| `rfp`, `notice_pdf_analysis` | T1 구조화 결과(제안요청서·입찰공고문), 쪽 번호 근거 포함 |
| `g2b_notice_lookup` | 나라장터 공고·첨부·정정 이력 |
| `rag_index_status` | 이번 문서의 RAG 색인 추가 결과 |
| `verification`, `routing_plan`, `retrieval_round`, `t15_retrieval_log` | T1.5 검증 결과, 다음 단계 계획(`deferred_manual` 포함), 추가 검색 회차 기록 |
| `review_history`, `review_decision` | Human Review 감사 기록 |
| `company_evidence_candidates`, `capability` | T2 회사 RAG 후보, 요구사항별 매칭(`rag_effect`) |
| `similar_projects`, `t3_query`, `t3_rerank_status`, `t3_expansion` | T3 유사 과거 사업, 재정렬 상태, 자동 확장 기록 |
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

---

## 9. 설정 파일(YAML)

Agent 프롬프트·회사 정책·판단 키워드·임계값은 코드가 아니라 `config/`의 YAML에서 관리한다. 코드를 고치지 않고 바꿀 수 있다.

| 파일 | 내용 |
|---|---|
| `config/settings.yaml` | 금액 기준, 요구사항 분류 키워드, 점수 가중치, PDF 근거 한도, 나라장터 API, T3 임계값·재정렬·확장, 실행 중 색인 |
| `config/policy.yaml` | 분석 대상 법인(㈜아이티센엔텍), 나라장터 검색어, 공통 검토 원칙, 샘플 데이터 안내문 |
| `config/checklist.yaml` | Go/No-Go 체크리스트(참가 가능 K1~K4 + 점수 S1~S5). 해설: [docs/go_no_go_checklist.md](docs/go_no_go_checklist.md) |
| `config/notice_filter.yaml` | 공고함 규칙 필터(금액·분야·계약방식·마감) |
| `config/participation.yaml` | 참가 조건 판정 규칙 |
| `config/rag_sources.yaml` | 문서 RAG 코퍼스에 넣을 원본 목록 |
| `config/agents.yaml`, `config/tasks.yaml` | CrewAI Agent 4개의 role·goal·backstory, Task 4개의 지시문 |

YAML을 고칠 때 주의할 점은 다음과 같다.

- `agents.yaml`·`tasks.yaml`의 `$target_legal_entity`, `$common_agent_rules`, `$g2b_search_terms`는 `policy.yaml` 값으로 채워진다.
- `{notice_summary}`, `{rfp_summary}`, `{company_summary}`, `{market_summary}`는 CrewAI가 실행할 때 채우는 입력이다. 지우지 않는다.
- 고친 뒤에는 `python tests/test_config.py`로 오타·누락을 확인한다(`config OK`가 나오면 정상).

Go/No-Go 체크리스트의 근거는 나라장터 3년치 용역 낙찰 351,025건 중 아이티센 그룹 낙찰 93건(`data/market/itcen_group_awards_3y.json`)이다.
다시 수집하려면 `scripts/collect_g2b_awards.py`를 실행한다(`G2B_SERVICE_KEY` 필요, 약 20분).

---

## 10. 폴더 구조와 저장 위치

```
run_web.py              웹 서버 실행(127.0.0.1:8000)
run.py                  CrewAI 경로 실행(보조)
setup.ps1               Windows 설치 스크립트 (+ requirements-windows-py312.txt)
config/                 설정 YAML (9장)
src/bid_review/         프로그램 본체
  rag/                    LangGraph 그래프·RAG·T1.5~T4 Node
  web/                    웹 백엔드(FastAPI)
  agent01~04_*.py         문서 추출·역량 매칭·시장·보고서
web/                    웹 화면(React)
scripts/                명령줄 도구 (아래 표)
tests/                  자동 테스트
data/                   입력 데이터(Git 포함)
  input/                  시연용 RFP
  test_cases/LT-01~08/    실제 공고 테스트 사례(rfp.pdf + notice.pdf)
  test_cases/LT-09/       합성 검증 사례(교육용, 조건 없는 Go 확인) + README.md
  past_rfps/              T3 과거 사업 원본(나라장터 제안요청서 + meta.json)
  notice_attachments/     나라장터 첨부 공고문
  company/, market/       회사 정보, 그룹 낙찰 데이터
docs/                   설계·기록 문서 (13장)
outputs/                실행 결과·색인·체크포인트(Git 제외, local_tests만 포함)
```

**scripts/ 도구**

| 분류 | 스크립트 |
|---|---|
| 처음 설치·색인 | `setup_indexes.py`, `setup_rag.py`, `build_rag_corpus.py`, `build_rag_search_index.py`, `build_semantic_index.py`, `build_company_rag_index.py`, `build_past_projects.py` |
| 실행 | `run_langgraph_review.py`, `run_hitl_review.py`, `rerun_reviews.py` |
| 데이터 수집·관리 | `collect_g2b_awards.py`, `fetch_notice_attachments.py`, `recollect_past_project.py` |
| 확인·평가 | `search_rag.py`, `search_company_rag.py`, `draw_langgraph.py`, `evaluate_thresholds.py`, `compare_workflow_modes.py` |

**실행 결과 저장 위치** (모두 `outputs/` 아래, Git 제외)

| 데이터 | 위치 |
|---|---|
| 검색 색인(문서·회사·과거 사업), 임베딩 캐시 | `outputs/rag/` |
| 수집 공고와 담당자 판단 | `outputs/notices/notices.json` |
| 웹 검토 결과 | `outputs/web/<실행시각>/` (CLI 결과 `outputs/offline`, `outputs/live`도 목록에 표시) |
| 결재 상태·이력 | 건 폴더 `workflow.json` |
| 결정·체크리스트 수정값·실행 방식 | 보고서 옆 `<보고서>.decision.json`, `.checklist.json`, `.run.json` |
| 검토 시작 시점의 판단 기준 | 건 폴더 `criteria.json` |
| 판단 기준 세트·적용 세트 | `outputs/criteria/sets/<이름>.json`, `outputs/criteria/active.json` |

보고서 JSON 자체는 고치지 않고, 사람의 판단은 옆 파일에 따로 남긴다.
SQLite 체크포인트 DB도 `outputs/`에 있으므로, 중단된 검토를 이어받으려면 그 PC의 DB가 필요하다.

---

## 11. 테스트

외부 호출 없이 가짜 응답으로 확인한다(비용 없음). `tests/conftest.py`가 회사 정보 갱신·웹 검색·실제 색인 쓰기를 꺼 둔다.

```bash
# 백엔드 — pytest로 실행한다(.venv에 없으면 먼저 pip install pytest)
.venv/bin/pip install pytest                              # Windows: .\.venv\Scripts\python.exe -m pip install pytest
PYTHONPATH=src .venv/bin/python -m pytest tests -q        # Windows PowerShell: $env:PYTHONPATH="src"; .\.venv\Scripts\python.exe -m pytest tests -q

# 프론트엔드
cd web && npm test && npm run build
```

2026-12-08 기준 백엔드 372개, 프론트엔드 39개 테스트가 모두 통과한다. 백엔드 전체는 몇 분 걸린다.

`README.md`의 그래프 그림이 코드와 다르면 `test_final_review.py`가 실패한다. 그래프를 바꿨다면 `python scripts/draw_langgraph.py`를 실행한다.

---

## 12. 보안·운영 장치와 알려진 한계

**보안·운영**

- 서버는 `127.0.0.1`에만 열린다. `Host`·`Origin` 검사로 CSRF와 DNS 리바인딩을 막는다.
- 상태를 바꾸는 API는 역할 헤더를 검사한다(없거나 틀리면 403).
- 업로드는 PDF 시그니처와 50MB 한도를 확인한다. 폴더·세트 이름은 경로 밖으로 나가지 못하게 검사한다.
- 검토는 한 번에 하나만 실행된다(동시 실행 요청은 409).
- live 실행은 비용이 들기 때문에 실행 방식은 항상 사용자가 고르고, 경고를 띄운다.
- `index.html`은 `no-cache`라 다시 빌드하면 새로고침 한 번으로 새 화면이 보인다.

**알려진 한계**

- 전체 검토 진행 상태는 서버 메모리에만 있다. 서버를 다시 켜면 진행 표시가 사라진다(만든 보고서는 남는다).
- 판단 기준 세트 이름은 바꿀 수 없다(복제 후 새 이름으로 저장한다).
- 체크리스트 항목(K1~K4, S1~S5) 자체를 추가·삭제하는 기능은 없다.

---

## 13. 관련 문서

| 문서 | 내용 |
|---|---|
| [docs/판정_규칙.md](docs/판정_규칙.md) | Go / 조건부 Go / No-Go / 보류 판정 규칙 |
| [docs/go_no_go_checklist.md](docs/go_no_go_checklist.md) | 체크리스트 해설과 근거 |
| [데이터_설명.md](데이터_설명.md) | 사용한 데이터 설명(데이터명·출처·실제/합성·역할·전처리·익명화·한계), 데이터 Level |
| [docs/final_project/langgraph_graph.md](docs/final_project/langgraph_graph.md) | LangGraph 그림 |
| [docs/final_project/tasks/](docs/final_project/tasks/) | 기말 과제 설계(문제 정의·RAG·State·일정) |
| [docs/final_project/implementation/](docs/final_project/implementation/) | 구현 기록(M1~M52, 팀원별 개선점) |
| [docs/final_project/local_test/](docs/final_project/local_test/) | 팀 로컬 재현: 실행 환경·실행 안내·LT-01~08 결과 |
| [data/test_cases/LT-09/README.md](data/test_cases/LT-09/README.md) | 합성 검증 사례 LT-09(조건 없는 Go) 설계·실측·재실행 |
| [docs/final_project/회의_개선점/](docs/final_project/회의_개선점/) | 회의 피드백과 개선 작업 |
