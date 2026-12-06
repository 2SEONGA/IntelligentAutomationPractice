# 03. 사례별 실행 결과

실행이 끝난 사례부터 아래 양식을 복사해 추가한다.

## LT-01

- 입력 파일:
  - RFP: `[혁신지원사업]동덕 정보시스템 통합유지보수 제안요청서(2026.02.09)_수정본.pdf`
  - 공고문: `[혁신지원사업]동덕 정보시스템 통합유지보수 입찰공고(2026.02.09)_수정본.pdf`
- 입력 폴더: `data/test_cases/LT-01/`
- 입력 특성: 일반 사례. 제안서 제출 마감(2026-02-23)은 지났으므로, 과거 공고의 일정 추출·문서 대조 사례로 기록한다.
- 실행 일시: 2026-12-03
- 실행 명령:

  ```bash
  .venv/bin/python run.py \
    --rfp data/test_cases/LT-01/rfp.pdf \
    --notice-pdf data/test_cases/LT-01/notice.pdf \
    --notice-no R26BK01329775 \
    --notice-order 000 \
    --mode live \
    --save-intermediate \
    --output "outputs/local_tests/LT-01"
  ```

- 실행 모드: `live` 최초 실행(품질 게이트 차단) → 수정 후 `offline` 재검증 → 수정 후 `live` 전체 실행
- 결과 폴더:
  - 최초 실행: `outputs/local_tests/LT-01/`
  - 수정 후 재검증: `outputs/local_tests/LT-01_recheck_v2/`
- 확인한 동작:
  - RFP와 공고문을 각각 분석하고 공고문 분석 결과(`debug/00_notice_analysis.*`)와 통합 분석 결과(`debug/01_rfp_analysis.*`)를 생성했다.
  - 문서 기본정보 품질 게이트가 `needs_manual_verification`으로 종료되어, 나라장터 API와 CrewAI Agent 2~4는 실행하지 않았다.
- 잘 작동한 점:
  - 공고번호·기관·마감일을 신뢰성 있게 확인하지 못한 상태에서 후속 입찰 판단을 진행하지 않고 차단했다.
  - RFP에서는 사업명, 추정금액(219,000,000원), 사업기간을 추출했다.
- 한계 또는 오류:
  - 공고문 p.1의 실제 입찰명 대신 설명 문장을 사업명으로 선택해 RFP 사업명과 충돌로 판정했다.
  - 두 PDF에는 나라장터 공고번호가 표기되지 않아 공고번호를 추출하지 못했다. 공고번호 `R26BK01329775-000`은 제공된 엑셀에서 **사람이 확인해 CLI 입력값으로 전달**했다. 이번 실행은 사업명·기관명으로 공고번호를 자동 탐색한 사례가 아니다.
  - RFP의 `주관기관 동덕여자대학교`와 공고문의 `동덕여자대학교` 표기를 발주·수요기관으로 인식하지 못했다.
  - `2026년 2월 23일(월) 14:00` 형식의 제출기한에서 날짜만 잡고 시간까지 정규화하지 못했다.
- 수정 후 재검증:
  - 엑셀에서 확인한 `--notice-no R26BK01329775 --notice-order 000`으로 나라장터 API의 공식 공고번호·기관 메타데이터를 입력 전에 단건 조회했다.
  - `입찰명`, 콜론 없는 `주관기관`, 요일 포함 날짜·시간 형식의 추출을 보완했다.
  - offline 재실행에서 Agent 1~4가 모두 완료됐고, 실행 상태는 `offline_evidence_executor`였다.
  - 이후 `live` 재실행에서도 Agent 1~4가 실제 LLM 작업으로 실행됐다. `crew_execution_manifest.json`의 `llm_tasks_executed` 값은 `true`이며, 실행 그래프는 `1 → (2 ∥ 3) → 4`로 기록됐다.
  - live 최종 보고서는 `입찰검토보고서_2026-12-03_035800_4ee9ba.md`로 생성됐다. 문서 상태는 `정상`이며, 공고번호·발주/수요기관·제출기한이 보고서에 반영됐다.
  - 최종 권고는 `No-Go`였다. 이는 문서 처리 오류가 아니라 내부 최소 사업금액 10억 원 대비 해당 사업 예산 2.19억 원이라는 설정된 판단 기준, 그리고 원본 증빙 미확인에 따른 결과다.
  - 시장·경쟁환경은 신뢰 가능한 유사 낙찰 URL을 확보하지 못해 `조회 근거 부족`으로 남았으며, 이 결과는 한계로 기록한다.
- 발표에 쓸 한 문장: "문서에 없는 공고번호와 형식이 다른 핵심정보 때문에 최초 실행은 안전하게 차단됐으나, 담당자가 외부 관리대장(엑셀)에서 확인해 입력한 공고번호로 나라장터 단건 대조와 표현형 보완을 수행한 뒤 실제 LLM 기반 Agent 1~4의 전체 분석 흐름이 완료됐다."

### LangGraph·RAG·HITL 재현 실행

- 실행 일시: 2026-12-03
- 체크포인트 DB: `outputs/local_tests/LT-01/langgraph_checkpoints.sqlite3`
- 1차 실행 ID: `lt01-memory-a`
- 1차 분기: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review`
  - 자격·실적 조건의 원문 판단이 필요해 `human_review`로 조건부 라우팅됐다.
  - 이는 자동으로 자격 충족을 확정하지 않은 정상 안전 동작이다.
- **시뮬레이션 담당자 승인** 후 실행 경로(장기 메모리·후속 Node 연결 검증용이며 실제 입찰 판단이 아님):
  `human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- RAG 결과:
  - 회사 자료 RAG는 67개 요구사항 그룹에서 총 90개 근거 후보를 반환했다.
  - 이 실행 환경에서는 OpenAI 임베딩 연결(`APIConnectionError`)이 실패해 의미 검색은 사용할 수 없었고, FTS5 키워드 검색으로 대체됐다.
  - 과거 사업 의미 검색도 같은 이유로 `unavailable`로 남았다. 검색 실패가 보고서 생성 자체를 중단시키지는 않았다.
- 최종 상태: `human_approved_company_matching_complete`, 보고서 검증 상태 `needs_review`
- 결과 폴더: `outputs/local_tests/LT-01/hitl/lt01-memory-a/`
- 해석: LangGraph의 사람 검토 분기와 RAG 실패 시 안전한 대체·한계 표시를 실제 PDF에서 확인했다. 의미 검색 품질 평가는 API 연결이 가능한 환경에서 별도로 재실행해야 한다.

### 최종 LangGraph 실행 (발표용 기록)

- 실행 ID: `lt01-final-a`
- 실행 경로: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- Human Review: RFP·공고문과 나라장터 첨부파일의 byte 일치를 확인하고, 219,000,000원(VAT 포함)을 담당자가 확인한 뒤 후속 분석을 승인했다.
- 결과: LangGraph 보고서가 생성됐고 AI 사전 권고는 `보류`다. 실행은 완료됐지만 T4 상태는 `generated_review_required`다.
- 한계: 금액 범위, 참가자격 세부 적용, 일정 근거와 회사·시장 증빙에 미확인 항목이 남아 자동 Go/No-Go 확정본으로 사용할 수 없다.
- 결과 파일: `outputs/local_tests/LT-01/langgraph-final/lt01-final-a/reports/review_bbebfpii/report.md`
- 진단 파일: `outputs/local_tests/LT-01/langgraph-final/lt01-final-a/reports/review_bbebfpii/diagnostic.md`

## LT-02

- 입력 파일:
  - RFP: `2. 제안요청서_글로벌바이오인력양성 교육지원 통합 플랫폼 구축_Ver1.4.pdf`
  - 공고문: `1. 공고문_글로벌바이오인력양성 교육지원 통합 플랫폼 구축 용역_Ver1.3.pdf`
- 입력 폴더: `data/test_cases/LT-02/`
- 입력 특성: PDF 두 건에는 나라장터 형식 공고번호가 없어, 담당자가 제공한 공고번호를 공식 API 단건 조회에 사용한 사례다.
- 실행 일시: 2026-12-03
- 실행 명령:

  ```bash
  .venv/bin/python run.py \
    --rfp data/test_cases/LT-02/rfp.pdf \
    --notice-pdf data/test_cases/LT-02/notice.pdf \
    --notice-no R26BK01661683 \
    --notice-order 000 \
    --mode live \
    --allow-market-api \
    --save-intermediate \
    --output outputs/local_tests/LT-02/crew-live-g2b-40b
  ```

- 공고번호 출처: 담당자 입력 `R26BK01661683-000` → 나라장터 공고 단건 API 조회. PDF 추출, 엑셀, 사업명·기관명 자동검색으로 얻은 번호가 아니다.
- 실행 모드: `live` — CrewAI LLM Task 4개를 실제 실행했다. 실행 명세의 `llm_tasks_executed`는 `true`이고 그래프는 `1 → (2 ∥ 3) → 4`다.
- API·문서 대조 결과:
  - API에서 기관 `재단법인 글로벌바이오인력양성허브 지원재단`, 예산 `700,000,000원`, 제안서 제출기한 `2026-08-14 10:00:00`을 받았다.
  - 공고문 p.1 및 RFP p.3의 사업비도 `700,000,000원`으로 대조됐다.
- 회사 자료 활용 근거:
  - 제공된 회사 공개자료의 수행실적·기술·인증 근거를 Agent 2 역량 검토에 전달했다. 관련 근거와 한계는 `debug/02_capability_matching.json`에 저장됐다.
  - 이 `run.py` 라이브 실행은 CrewAI Task 검증이다. LangGraph의 별도 RAG Node(T2/T3) 실행은 포함하지 않으므로, 이를 LangGraph RAG 성공으로 기록하지 않는다.
  - 시장·낙찰정보 API는 `입력범위값 초과` 오류로 URL 기반 유사 낙찰 근거를 확보하지 못했고, Agent 3은 이를 `insufficient_data`로 표시했다. 오류를 사실로 기록하고 임의의 시장 정보를 생성하지 않은 결과다.
- 최종 결과:
  - 규칙 기반 최종 권고: `No-Go` — 사업금액 `700,000,000원`이 내부 최소 기준 `4,000,000,000원`보다 작고, 참가자격·실적·인증 원본 증빙이 미확인이라는 근거다.
  - LLM Agent 4의 보조 권고: `보류`. 최종 결정자는 `사업 담당자`로 명시됐다.
- 결과 파일:
  - 최종 보고서: `outputs/local_tests/LT-02/crew-live-g2b-40b/입찰검토보고서_2026-12-03_131631_523670.md`
  - 실행 명세: `outputs/local_tests/LT-02/crew-live-g2b-40b/crew_execution_manifest.json`
  - Agent별 LLM 요약: `outputs/local_tests/LT-02/crew-live-g2b-40b/debug/agent_*_summary.json`
- 잘 작동한 점:
  - PDF에 번호가 없어도 담당자 입력 번호로 공고 기본정보를 API에서 보완하고, LLM 기반 Agent 1~4와 최종 보고서까지 실제 실행했다.
  - 공개 근거와 원본 증빙 필요 항목을 분리해, 공개자료만으로 입찰 자격을 확정하지 않았다.
- 한계 또는 오류:
  - 공고번호 자동탐색 기능을 검증한 사례는 아니다.
  - 나라장터 낙찰정보 API 오류 때문에 시장·유사 낙찰 근거는 확보하지 못했다.
- 발표에 쓸 한 문장: "공고번호가 없는 PDF 쌍에 담당자가 입력한 번호를 결합해 나라장터 공식 정보로 교차검증하고, CrewAI의 병렬 Agent 분석과 근거 기반 No-Go 보고서 생성을 실제로 완료했다."

### 최종 LangGraph 실행 (발표용 기록)

- 실행 ID: `lt02-final-a`
- 실행 경로: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- Human Review: 원문에서 700,000,000원(VAT 포함)을 확인하고, 참가자격·공동수급 조건은 최종 입찰 판단 전에 확인한다는 조건으로 후속 분석을 승인했다.
- 결과: LangGraph 보고서가 생성됐고 AI 사전 권고는 `보류`다. 문서와 나라장터 공고 첨부파일은 byte 일치했지만, T1.5 상태는 `conflict`, T4 상태는 `generated_review_required`다.
- 한계: 사업금액 후보·일정 근거가 자동 확정되지 않았고, 참가자격과 공동수급 조건의 충돌·적용 범위가 남았다. 시장·낙찰정보 API도 `입력범위값 초과` 오류로 URL 근거를 제공하지 못했다.
- 결과 파일: `outputs/local_tests/LT-02/langgraph-final/lt02-final-a/reports/review_zfiwv_fa/report.md`
- 진단 파일: `outputs/local_tests/LT-02/langgraph-final/lt02-final-a/reports/review_zfiwv_fa/diagnostic.md`

## LT-03

- 입력 파일:
  - RFP: `공고_제안요청서.pdf`
  - 공고문: `R26BK01860327_입찰공고서_문화체육관광부.pdf`
- 입력 폴더: `data/test_cases/LT-03/`
- 입력 특성: 81억 5,600만 원 규모의 2년 정보시스템 통합유지운영 사업이며, 공동수급체 구성·지분율 조건을 확인해야 하는 사례다.
- 실행 일시: 2026-12-03
- 실행 명령:

  ```bash
  .venv/bin/python run.py \
    --rfp data/test_cases/LT-03/rfp.pdf \
    --notice-pdf data/test_cases/LT-03/notice.pdf \
    --notice-no R26BK01860327 \
    --notice-order 000 \
    --mode live \
    --allow-market-api \
    --save-intermediate \
    --output outputs/local_tests/LT-03/crew-live-g2b-40b
  ```

- 공고번호 출처: 담당자 입력 `R26BK01860327-000` → 나라장터 공고 단건 API 조회.
- 실행 모드: `live` — 실행 명세의 `llm_tasks_executed`가 `true`이며, CrewAI는 `1 → (2 ∥ 3) → 4` 순서로 완료됐다.
- API·문서 대조 결과:
  - 공고번호 `R26BK01860327`, 입찰공고·계약 담당 `조달청`, 수요기관 `문화체육관광부`, 사업금액 `8,156,000,000원`, 제안서 제출기한 `2026-12-30 10:00`이 보고서에 반영됐다.
  - 공고문 p.2의 전체 사업금액 `8,156,000,000원`과 40억 원 내부 규모 기준을 대조해 `기준 충족`으로 판정했다.
- 최종 결과:
  - 규칙 기반 최종 권고: `보류` — 규모 기준은 충족하지만 참가자격, 원본 실적·인증 증빙, 공동수급체 구성·지분율을 추가 확인해야 한다.
  - LLM Agent 4의 보조 권고도 `보류`이며, 최종 결정자는 `사업 담당자`로 남겼다.
- Conditional Routing:
  - 이번 실행은 `run.py`의 CrewAI 라이브 흐름이므로 LangGraph의 `retrieve_more` 또는 `human_review` 분기는 실행하지 않았다. 따라서 LT-03은 CrewAI live 검증 사례로 기록하며, LangGraph Conditional Routing은 별도 실행에서 검증한다.
- 결과 파일:
  - 최종 보고서: `outputs/local_tests/LT-03/crew-live-g2b-40b/입찰검토보고서_2026-12-03_134557_207b35.md`
  - 실행 명세: `outputs/local_tests/LT-03/crew-live-g2b-40b/crew_execution_manifest.json`
  - Agent별 LLM 요약: `outputs/local_tests/LT-03/crew-live-g2b-40b/debug/agent_*_summary.json`
- 잘 작동한 점:
  - 담당자 입력 공고번호를 API로 대조해 문서 추출값에 사업금액·기관·제출기한을 보완했다.
  - 규모 기준 충족만으로 참여 가능을 확정하지 않고, 증빙·공동수급 조건이 남아 있으면 `보류`로 판단했다.
- 한계 또는 오류:
  - 나라장터 낙찰정보 API는 `입력범위값 초과` 오류로 시장·유사 낙찰 URL 근거를 확보하지 못했다.
  - 이번 실행만으로는 LangGraph의 조건부 라우팅을 검증하지 못했다.
- 발표에 쓸 한 문장: "81억 원 규모 공고에서 공식 API와 PDF를 교차검증하고, CrewAI가 규모 기준 충족과 별개로 참가자격·공동수급·원본 증빙의 불확실성을 감지해 보류 결론을 제시했다."

### 최종 LangGraph 실행 (발표용 기록)

- 실행 ID: `lt03-final-a`
- 실행 경로: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- Conditional Routing: RFP의 사업금액 8,156,000,000원과 나라장터 배정예산 8,202,484,680원이 불일치해 `human_review`로 분기했다. 담당자는 RFP p.4의 8,156,000,000원을 확인하고, API 금액 차이는 최종 입찰 판단 전에 확인한다는 조건으로 후속 분석을 승인했다.
- 결과: LangGraph 보고서가 생성됐고 AI 사전 권고는 `보류`다. T1.5 상태는 `conflict`, T4 상태는 `generated_review_required`다.
- 한계: 금액 불일치는 자동 해결되지 않았고, 입찰참가자격 절과 일정의 원문 근거도 담당자 확인 대상으로 남았다. 시장·낙찰정보 API 오류로 유사 낙찰 URL 근거를 확보하지 못했다.
- 결과 파일: `outputs/local_tests/LT-03/langgraph-final/lt03-final-a/reports/review_qzyxvqck/report.md`
- 진단 파일: `outputs/local_tests/LT-03/langgraph-final/lt03-final-a/reports/review_qzyxvqck/diagnostic.md`

## LT-04

- 입력 파일:
  - RFP: `(RFP)27년 빅데이터, 정보분석 운영 및 유지관리 사업.pdf`
  - 공고문: `(재공고서)27년 빅데이터,정보분석 운영 및 유지관리 사업_261118.pdf`
- 공고번호: 담당자 입력 `R26BK01838486-000` → 나라장터 공고 단건 API 조회
- 입력 특성: 재공고, 공동수급·하도급 적정성, 대기업 참여제한 조건이 함께 있는 국세청 장기 유지관리 사례.
- 실행 일시: 2026-12-03
- 실행 ID: `lt04-final-b`
- 실행 경로: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- Human Review: RFP·공고문 원문에서 국세청 사업과 6,371,823,000원(VAT 포함)을 확인한 뒤 후속 분석을 승인했다.
- 시스템 처리 결과:
  - 공고문은 나라장터 첨부파일과 `byte_match`, 공고 변경 이력은 `no_changes`로 확인됐다.
  - 보고서에 국세청, 사업명, 사업금액, 참가자격·대기업 참여제한·공동수급 조건이 반영됐다.
  - LangGraph 실행은 완료됐지만 T1.5 상태는 `conflict`, T4 상태는 `generated_review_required`, AI 사전 권고는 `보류`다.
- 결과 파일:
  - 최종 보고서: `outputs/local_tests/LT-04/langgraph-final/lt04-final-b/reports/review_vqsl0e34/report.md`
  - 진단 파일: `outputs/local_tests/LT-04/langgraph-final/lt04-final-b/reports/review_vqsl0e34/diagnostic.md`
- 잘 작동한 점:
  - 첫 실행에서 잘못 조합된 문서의 핵심정보 충돌을 확인했고, 올바른 RFP 교체 후 재실행에서는 사업명·기관·금액을 올바르게 반영했다.
  - 참가자격·공동수급·하도급 조건을 원문 페이지와 함께 구조화했다.
- 한계 또는 오류:
  - 사업금액의 총액·범위와 RFP 일정은 자동 확정되지 않아 담당자 확인이 남았다.
  - RFP와 공고문이 서로 다른 사업인지 직접 판정하는 기능은 부족해, 첫 잘못된 조합은 핵심정보 충돌을 통해 간접적으로만 보류됐다.
- 발표에 쓸 한 문장: "재공고문과 RFP를 API·원문으로 대조하고, 공동수급·하도급·대기업 참여제한처럼 복합적인 입찰 조건을 구조화했지만 원문 범위가 불명확한 항목은 보류로 남겼다."

## LT-05

- 입력 파일:
  - RFP: `(제안요청서)27~29 정보시스템 유지관리사업.pdf`
  - 공고문: `(공고서) 용역_협상_SWO_국가_일반_국내_유지관리_0036,1468_40억미만_공동,하도급적정….pdf`
- 공고번호: 담당자 입력 `R26BK01815350-000` → 나라장터 공고 단건 API 조회
- 입력 특성: 3년 장기 유지관리, 정보통신공사업·SW사업자 등록, 공동수급, 하도급 적정성 평가 조건이 결합된 고난도 사례.
- 실행 일시: 2026-12-03
- 실행 ID: `lt05-final-a`
- 실행 경로: `t1_extract → g2b_notice_lookup → t15_verify → t15_route → human_review → t2_company_rag_retrieval → t2_company_match → t3_similar_projects → t23_evaluate → t4_report → t4_validate`
- Human Review: 병무청 사업과 전체 사업금액 6,954,117,000원(VAT 포함)을 확인한 뒤 후속 분석을 승인했다.
- 시스템 처리 결과:
  - 공고문은 나라장터 첨부파일과 `byte_match`, 공고 변경 이력은 `no_changes`로 확인됐다.
  - 보고서에 병무청, 3년 사업기간, 전체 사업금액, 보안·하도급·공동수급 관련 조건이 반영됐다.
  - LangGraph 실행은 완료됐지만 T1.5 상태는 `conflict`, T4 상태는 `generated_review_required`, AI 사전 권고는 `보류`다.
- 결과 파일:
  - 최종 보고서: `outputs/local_tests/LT-05/langgraph-final/lt05-final-a/reports/review_b5t5xk7s/report.md`
  - 진단 파일: `outputs/local_tests/LT-05/langgraph-final/lt05-final-a/reports/review_b5t5xk7s/diagnostic.md`
- 잘 작동한 점:
  - 장기 유지관리·공동수급·하도급 관련 원문 조건을 구조화하고, Human Review 승인 뒤 RAG·유사사업·T4 보고서까지 완료했다.
- 한계 또는 오류:
  - 참가자격 절·일정·금액 범위가 자동으로 완전히 확정되지 않아 담당자 검토가 필요하다.
  - 최종 보류는 오류가 아니라 원본 실적·인증·참여 인력 증빙이 입력 자료에 없기 때문이며, 자동 입찰참여 확정을 하지 않는 안전 동작이다.
- 발표에 쓸 한 문장: "3년 장기 유지관리 공고의 공동수급·하도급·보안 조건을 분석했으며, 증빙이 부족한 참가자격은 자동 확정하지 않고 Human Review와 보류 판단으로 처리했다."


## 2026-12-07 재실행: 조건부 라우팅 보강 뒤 LT-01 실행 경로

라우팅 규칙을 두 군데 바꾼 뒤 LT-01을 **API 키 없이**(OpenAI·나라장터 키 제거, 회사 정보 자동 갱신·웹 검색 끔) 다시 실행했다.

1. T1.5: 담당자 판단 항목(참가자격)이 있어도 근거 부족(`retrieve_more`)·해석 오류(`reanalyze`) 보완을 먼저 실행하고,
   판단 항목은 `routing_plan.deferred_manual`에 남겼다가 담당자 검토로 넘길 때 함께 보낸다.
2. T4 이후: `t4_validate → t4_route` 조건부 분기(재생성 / 최종 검토 / 종료)와 `final_review` 중단 지점을 추가했다.

### 경로 1 — 키 없이 실행: 이번 문서를 색인에 넣고 추가 검색이 근거를 찾음

명령: `python scripts/run_langgraph_review.py --rfp data/test_cases/LT-01/rfp.pdf --notice-pdf data/test_cases/LT-01/notice.pdf`
(빈 색인에서 시작: `BID_REVIEW_RAG_DIR`를 새 폴더로 지정, OpenAI·나라장터 키 없음)

```
t1_extract → g2b_notice_lookup → t15_verify(human_review) → t15_route(retrieve_more, 대상 6)
→ targeted_retrieval → t15_reverify → t15_route(retrieve_more, 대상 5)
→ targeted_retrieval → t15_reverify → t15_route(human_review) → human_review
```

- 이번 문서 색인: `rag_index_status` = RFP `새 색인 생성, indexed 84`, 공고문 `indexed 9`(의미 검색 색인 없음 → 키워드 검색만).
  예전에는 웹 실행에서만 색인에 넣어 CLI에서는 추가 검색 결과가 0건이었다.
- 공고번호가 없어도 공고문 PDF의 document_id로 검색해 공고문 청크가 잡힌다.
- 1회차: 대상 6건 중 3건에서 청크를 찾음. `estimated_price_krw`는 RFP p.28·p.4, 공고문 p.1 근거로 `근거 부족 → 근거 찾음·담당자 확인`,
  `budget_krw`(RFP p.4, 공고문 p.1), `bid_deadline`(공고문 p.3, RFP p.21·22)은 근거를 찾았지만 금액 범위·일정 해석이 남아 근거 부족 유지.
- 2회차: 대상 5건(1건 감소). 한도 2회를 쓰고 담당자 검토로 넘김. 담당자 판단 항목(참가자격 11건)은 함께 넘김.
- 테스트: `tests/test_t15_indexing.py`(빈 색인 → 색인 생성 → 청크 검색 → 대상 수 감소).

### 경로 2 — 담당자 승인 후 재개: `t4_route`를 거쳐 `final_review`

SQLite checkpoint(`hitl_runtime.start_review` / `resume_review`)로 위 지점에서 멈춘 뒤 담당자 승인(사업금액 직접 확인 포함)으로 재개했다.

```
… → human_review(approve) → t2_company_rag_retrieval → t2_company_match → t3_similar_projects
→ t23_evaluate(needs_review) → t4_report → t4_validate(needs_review) → t4_route(final_review)
→ final_review [중단] → (본부장 approve) → final_review(final_review_complete) → END
```

- `t4_route` 사유: `보고서 검증에서 근거·판단 보완 필요 / T2·T3 근거 평가 확인 항목 89건 → 담당자 최종 검토`.
- AI 권고는 No-Go(내부 사업규모 기준 미달: 2.19억 < 40억). 최종 검토에서 본부장이 `approve`해 `final_decision = No-Go`로 끝났다.
- 웹에서는 결재함의 본부장 결정(또는 반려)이 이 `final_review` 중단 지점을 재개한다(권고와 같으면 approve, 다르면 override).
- 이 환경에는 과거 사업 색인이 없어 T3는 `unavailable`이었다(`scripts/build_past_projects.py` 실행 필요).
- 판정이 확정(Go·조건부 Go·No-Go)이고 보고서 검증이 `passed`면 `t4_route(end) → END`로 바로 끝난다(단위 테스트 `tests/test_final_review.py`).

## 2026-12-07 LT-01~08 키 없는 실행: T1.5 경로와 t4_route 분기

검증·평가 항목을 **차단성(blocking)**과 **참고(advisory)**로 나눈 뒤, LT-01~08을 키 없이 실행했다(OpenAI·나라장터 키 없음, 빈 색인에서 시작).
각 사례는 SQLite checkpoint로 시작 → T1.5 담당자 검토에서 승인(사업금액 확인 포함) → 재개 순서로 돌렸다.

- 차단성: 데이터 불일치(failed), 사업금액·마감일 원문 근거 없음, T1 금액 불일치, 참가자격 미충족 의심(판정과 어긋날 때), 법인명 불일치, 공고 식별 충돌, 참가자격 항목 없음
- 참고: 기술 요구사항 부분 충족·확인 필요, 담당자가 승인한 T1.5 미확인 항목, 담당자 직접 입력 금액, 시장·유사 사업 데이터 부족, 회사 증빙 한계
- 마감일 근거는 제안요청서·입찰공고문·나라장터 입찰 마감 중 하나에 쪽 번호가 있으면 인정한다(마감일은 보통 공고문에 있음).

| 사례 | T1.5 경로 | 추가 검색(대상 수 / 찾은 청크) | AI 판정 | t4_route 결과 | 사유 |
|---|---|---|---|---|---|
| LT-01 | 추가 검색 2회 → 담당자 | 6 → 5 / 17 | No-Go | **end** | 차단성 항목 없음(내부 사업규모 미달 2.19억 < 40억), 참고 97건 |
| LT-02 | 추가 검색 2회 → 담당자 | 6 → 4 / 27 | No-Go | **final_review** | 마감일 원문 근거 없음(`deadline_evidence`) |
| LT-03 | 추가 검색 2회 → 담당자 | 5 → 2 / 21 | 조건부 Go | **end** | 차단성 항목 없음(공고문 p.2 마감일), 참고 381건 |
| LT-04 | 문서 간 충돌 → 즉시 담당자 | — | 조건부 Go | **end** | 차단성 항목 없음, 참고 571건 |
| LT-05 | 문서 간 충돌 → 즉시 담당자 | — | 조건부 Go | **end** | 차단성 항목 없음, 참고 185건 |
| LT-06 | 문서 간 충돌 → 즉시 담당자 | — | No-Go | **final_review** | 마감일 원문 근거 없음 |
| LT-07 | 문서 간 충돌 → 즉시 담당자 | — | 조건부 Go | **final_review** | 마감일 원문 근거 없음 |
| LT-08 | 추가 검색 2회 → 담당자 | 6 → 5 / 41 | No-Go | **final_review** | 마감일 원문 근거 없음 |

- '문서 간 충돌'은 계약기간(`contract_period`) 후보가 문서마다 달라 자동 보완으로 풀 수 없는 경우다. 그래서 추가 검색 없이 바로 담당자에게 넘어간다.
- `final_review` 4건은 모두 키 없는 실행이라 나라장터 입찰 마감을 조회하지 못했고, 문서에서도 마감일 쪽 근거를 찾지 못했다.
  나라장터 키가 있으면 입찰 마감(`bidClseDt`)이 근거가 되어 결과가 달라질 수 있다.
- 참고 항목은 보고서 '참고 항목 N건'과 웹 요약 화면(결재 때 함께 보기)에 표시되고, 흐름을 막지 않는다.
