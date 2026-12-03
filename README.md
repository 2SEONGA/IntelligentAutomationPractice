# 공공 SI 입찰 참여 검토 시스템

공공 SI 입찰의 RFP·공고문을 대조하고, 나라장터 정보·회사 자료 RAG·Human Review를 거쳐 사전 검토 보고서를 만드는 프로젝트입니다.

## 팀원 로컬 재현: LangGraph 테스트 경로

최종 프로젝트의 로컬 테스트는 `local_test` 브랜치에서 다음 순서로 실행합니다.

```bash
git checkout local_test
python3.12 -m venv .venv
.venv/bin/pip install -e .
cp .env.example .env
```

`.env`에는 본인 또는 팀에서 발급받은 나라장터 키를 넣어야 합니다.

```env
G2B_BID_NOTICE_KEY=
# 또는 G2B_SERVICE_KEY=
```

OpenAI 기반 의미 검색·CrewAI live 실행까지 재현하려면 `OPENAI_API_KEY`도 필요합니다. 키는 Git·채팅·결과물에 저장하지 않습니다.

입력 PDF는 `data/test_cases/LT-01`~`LT-08`에 각 사례별 `rfp.pdf`, `notice.pdf`로 포함되어 있습니다. 자세한 시작·승인·재개 절차는 아래 문서를 따릅니다.

- [로컬 실행 환경](docs/final_project/local_test/01_environment.md)
- [팀 공용 실행 안내](docs/final_project/local_test/07_team_runbook.md)
- [테스트 결과 공유 초안](docs/final_project/local_test/08_team_share_test_draft.md)

> 참고: `outputs/` 아래의 새 실행 결과와 SQLite 체크포인트 DB는 기본적으로 Git ignore 대상입니다. LT-01~08의 선별된 최종 증빙은 예외적으로 커밋되어 있지만, 팀원이 새로 실행한 결과는 별도 보존해야 합니다. 같은 입력의 새 실행은 재현할 수 있지만, 기존 실행을 이어받으려면 해당 PC의 DB가 필요합니다.

## CrewAI 별도 실행 경로

`run.py --mode live`는 CrewAI Agent 1 → Agent 2·3 병렬 → Agent 4를 별도로 검증하는 경로입니다. LangGraph/HITL 명령과 하나의 실행에서 합쳐지지 않으므로, 발표에서는 두 실행 경로를 구분해 설명합니다.

- CrewAI 단독 입력: `data/input`의 PDF와 `data/company/company` 회사 JSON
- 키 없는 실행: `.venv/bin/python run.py --mode offline --save-intermediate`
- 실제 CrewAI 실행: `.env`에 `OPENAI_API_KEY`를 설정한 뒤 `.venv/bin/python run.py --mode live --save-intermediate`
- 이번 회차 변경 사항: [docs/변경사항_2026-10-27.md](docs/변경사항_2026-10-27.md)
- 웹페이지: 처음 한 번 `cd web && npm install && npm run build`, 실행은 `.venv/bin/python run_web.py` → http://127.0.0.1:8000 ([실행안내](실행안내.md#웹페이지로-실행))
  - 메뉴: 대시보드 · 공고함(나라장터 수집·규칙 필터) · 검토 · 결재함 · 의사결정 이력 · 판단 기준(기본 + 사용자 기준 세트, 본부장이 적용), 시작 화면에서 담당자/본부장 역할 선택
  - 공고 수집 키: `.env`에 `G2B_BID_NOTICE_KEY` (조달청_나라장터 입찰공고정보서비스)
  - 웹 전체 기능·화면·API·저장 위치 정리: [WEB_README.md](WEB_README.md)

CrewAI Task의 병렬 실행과 context 연결은 [공식 문서](https://docs.crewai.com/v1.15.28/en/concepts/tasks)를 참고했습니다.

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
