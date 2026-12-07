# data 브랜치 변경사항 (local_test → data)

**비교 기준**: `local_test` 브랜치 → `data` 브랜치  
**커밋 수**: 29개 | **변경 파일**: 95개 | **코드 변화**: +5,626 / −686 줄

---

## 1. T1.5 RAG 검증 강화

### 1-1. 자동 확인 (Auto-Confirm)
**파일**: `rag/workflow.py` — `reverify_after_retrieval`

추가 검색으로 가져온 증거가 T1 추출값과 일치하면 담당자 개입 없이 `CONFIRMED`로 자동 처리.

| 조건 | check_id | 처리 |
|------|----------|------|
| 금액 오차 ≤0.5% | `auto_confirm_amount` | CONFIRMED |
| 날짜 8자리 일치 | `auto_confirm_date` | CONFIRMED |

### 1-2. 자동 수정 (Auto-Correct) ← 신규
**파일**: `rag/workflow.py` — `reverify_after_retrieval`

신뢰도 높은 출처(`rfp_pdf`, `notice_pdf`, `g2b_notice_metadata` 또는 의미 검색 유사도 ≥0.75)에서 T1 추출값과 **다른** 값을 발견하면 T1 자체를 수정하고 `state["rfp"]`도 함께 보정.

| 조건 | check_id | 처리 |
|------|----------|------|
| 금액 차이 >0.5% + 신뢰 출처 | `auto_correct_amount` | claim.claim 갱신 + rfp 보정 + CONFIRMED |
| 날짜 불일치 + 신뢰 출처 | `auto_correct_date` | claim.claim 갱신 + rfp 보정 + CONFIRMED |

> `state["rfp"].basic_info.budget_krw.value` 와 `project_summary.budget_krw` 모두 갱신되어 이후 T4 보고서에 즉시 반영됨.

### 1-3. 라우팅 개선
**파일**: `rag/conditional_routing.py`

- **이전**: 담당자 판단 항목(HUMAN_REVIEW)이 있으면 자동 보완 전에 담당자에게 넘겼음.
- **이후**: 자동 보완(재분석 → 추가 검색)을 먼저 실행하고, 처리 후에도 남은 항목만 담당자에게 넘김.
- 차단성(`amount`, `schedule`, `eligibility`) vs 참고 항목을 분류해 `deferred_manual` 메타데이터에 기록.

### 1-4. T1.5 색인 자동 추가
**파일**: `rag/live_index.py`, `rag/corpus.py`

CLI와 웹 실행 모두에서 검토 중인 RFP·공고문을 T1.5 검색 색인에 자동 추가. 공고번호 없이도 공고문 검색 가능.

---

## 2. T4 보고서 생성 개선

### 2-1. T4 이후 조건부 라우팅 + 최종 검토
**파일**: `rag/final_review.py` (신규), `rag/workflow.py`

```
T4 → validate → t4_route → [end | final_review(HITL)]
```

- 검증 통과 → `end`로 종료.
- 차단성 실패 항목 존재 → `final_review`(담당자 최종 검토)로 분기.
- `final_review`와 `pause_for_human_review`는 응답 스키마가 다름 (혼용 불가).

### 2-2. 보고서 재생성
**파일**: `rag/report_nodes.py` — `repair_report`

`t4_route regenerate` 경로에서 직전 검증의 실패 항목(`failed` check)을 입력으로 받아 보고서를 자동 보정.  
예: `budget_evidence` 실패 → `project_scale.status = "확인 필요"` 로 재설정.

### 2-3. 3단계 판단 근거 Findings
**파일**: `rag/report_nodes.py` — `_structured_layer_findings`

| Finding topic | 내용 |
|---------------|------|
| 참가 가능성 — 1단계 | 법적 필수 조건 충족/미충족/보류 요약 |
| 수행 가능성 — 2단계 | 요구사항 매칭 충족/미충족/확인 필요 카운트 |
| 사업 매력도 — 3단계 | 경쟁사 수, 시장 규모, 반복 발주 여부 |

### 2-4. T3 경쟁 강도 반영
**파일**: `rag/report_nodes.py` — `_t3_competition_note`

유사 사업 참여사 중앙값 ≥3개사이면 Go → 조건부 Go로 자동 조정.

### 2-5. 체크리스트 종합 평가 → T4 통합 ← 신규
**파일**: `rag/report_nodes.py` — `generate_t4_report`

`checklist.evaluate()` + `summarize()`를 T4 보고서 생성 시 직접 호출.

| 체크리스트 결과 | T4 처리 |
|----------------|---------|
| K1-K4 불합격(미충족) | 판정을 No-Go로 강제 |
| 미결정 항목 존재 + Go 판정 | bid_conditions에 미결정 메모 추가 |
| 항상 | "체크리스트 종합 평가" Finding 추가 |

### 2-6. RAG 근거 → 판단 반영 표
**파일**: `rag/rag_usage.py` (신규)

T1.5 각 회차에서 사용한 질의·청크·전/후 검증 상태를 `report_details.rag_usage`에 기록.  
웹 UI CoreReview 탭에서 확인 가능.

---

## 3. 보고서 검증 (report_validation) 강화

### 3-1. 기존 추가 항목 (data 브랜치 초기)

| check_id | 내용 | blocking |
|----------|------|---------|
| `t15_budget_consistency` | T1.5 확인 금액 ≠ 보고서 "확인 필요" 상태 | No |
| `participation_decision_consistency` | participation.decision=No-Go ≠ decision_status | No |
| `participation_hold_consistency` | participation.decision=보류 ≠ decision_status | No |

### 3-2. 독립 검증 완성 ← 신규

| check_id | 검증 내용 | blocking |
|----------|-----------|---------|
| `t15_correction_applied` | T1.5 자동 수정값이 보고서 project_scale에 반영됐는지 | No |
| `no_go_factual_basis` | No-Go 판정인데 미충족 근거나 체크리스트 불합격이 없을 때 | No |
| `checklist_ko_inconsistency` | 체크리스트 K1-K4 No-Go인데 최종 판정이 No-Go가 아닐 때 | No |
| `checklist_integration` | Go 판정인데 체크리스트 종합 평가 Finding이 없을 때 | No |

---

## 4. 참가 조건 판단 — 신규 모듈

**파일**: `participation.py` (신규 338줄), `config/participation.yaml`

공고문의 참가자격 조항에서 조건만 추출해 세 가지로 분류:

| 분류 | 의미 | 판정 영향 |
|------|------|-----------|
| 법적 필수 (`legal`) | 미충족이면 입찰 불가 | No-Go / 보류 |
| 기간 안에 확보 가능 (`securable`) | 마감 전 획득 가능 | 조건부 Go |
| 참고 (`reference`) | 판정에 영향 없음 | — |

회사 정보(나라장터 자동 수집 + 과거 낙찰 실적 추정 + 회사 자료)와 대조해 `ParticipationResult` 모델로 반환.  
K1~K4 체크리스트가 이 결과를 직접 참조.

---

## 5. 회사 정보 자동 갱신

**파일**: `company_refresh.py` (신규 328줄)

나라장터 API를 통해 회사의 사업자등록번호·업종코드·SW사업자 여부 등을 자동 수집.  
`scripts/rerun_reviews.py`와 연동해 오래된 검토 일괄 재실행 가능.

---

## 6. RAG 검색 품질 개선

**파일**: `agent02_match.py` (+588줄 재작성), `evidence_search.py` (신규)

- `COMPANY_MIN_SCORE = 0.36` / `COMPANY_STRONG_SCORE = 0.72` 이중 임계값으로 단일 후보 허용 조건 강화.
- 단일 후보는 강한 기준(≥0.72 또는 공식 출처)만 판단에 반영.
- `evidence_search.py`: 증거 검색 로직을 별도 모듈로 분리.

---

## 7. 개인정보 처리

**파일**: `privacy.py` (신규 74줄)

나라장터 API 응답, 색인 문서, 보고서에서 담당자 개인정보(이름·연락처)를 제거하는 필터.  
CLI와 웹 실행 모두 적용.

---

## 8. 운영 스크립트 추가

| 파일 | 기능 |
|------|------|
| `scripts/setup_indexes.py` | 새 clone 환경에서 T1.5 검색 색인을 한 번에 설정 |
| `scripts/rerun_reviews.py` | 조건에 맞는 과거 검토 일괄 재실행 |
| `scripts/draw_langgraph.py` | LangGraph 실행 그래프 PNG 생성 |

---

## 9. 웹 UI 개선

| 파일 | 개선 내용 |
|------|-----------|
| `SummaryCards.tsx` | 요약 카드 레이아웃 대폭 개선 (+136줄) |
| `CoreReviewTab.tsx` | T1.5 RAG 근거 표 추가, 항목별 검증 상태 표시 |
| `CapabilityTab.tsx` | 역량 매칭 표 칸 순서 수정, 판단·근거 가독성 개선 |
| `coreSummary.ts` | 핵심 요약 로직 별도 모듈화 (신규 108줄) |
| `Dashboard.tsx` | 웹 검색 비용 기록, 화면 문구 정리 |
| 결재 플로우 | `final_review` HITL 노드와 웹 결재 화면 연결 |

---

## 10. 테스트 현황

| 구분 | local_test | data |
|------|-----------|------|
| 전체 테스트 수 | - | **372** |
| 신규 테스트 파일 | — | 15개 |
| 회귀 | — | 0개 |

**신규 테스트 파일**:
`test_app_v2.py`, `test_company_refresh.py`, `test_conditional_routing.py`, `test_correction_notice.py`,  
`test_evidence_search.py`, `test_final_review.py`, `test_g2b_context.py`, `test_hold_rules.py`,  
`test_participation_rules.py`, `test_privacy.py`, `test_rag_judgment.py`, `test_t15_auto_rules.py`,  
`test_t15_indexing.py` 등

---

## 변경 요약

```
local_test  ──────────────────────────────────────────── data
              │                                             │
   단순 T1.5 검증 (확인/미확인)             T1 자동 수정까지 완성
   체크리스트 독립 실행                     체크리스트→T4 판정 통합
   논리 일관성 검증만 존재                  독립 교차 검증 완성
   참가 조건 판단 없음                      participation.py 신규
   T4 보고서 생성 후 종료                   t4_route + final_review 분기
   RAG 근거 추적 없음                       rag_usage 표 추가
   회사 정보 수동 관리                      company_refresh 자동화
```
