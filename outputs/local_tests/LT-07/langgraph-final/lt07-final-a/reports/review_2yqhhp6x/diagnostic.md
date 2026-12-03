# LangGraph 실행 진단

상태: 담당자 검토 필요 · 미확인 사항 포함

- 실행 ID: lt07-final-a
- 공고 ID: R26BK01863152:000
- RFP 문서 ID: 7170341d046663f8
- 실행 처리 상태: human\_approved\_company\_matching\_complete
- T1.5 상태: conflict
- T4 생성 상태: generated\_review\_required

## 담당자 확인 사유

- amount: retrieve\_more — 후보 누락, VAT/범위 모호성 또는 문서 간 차이가 남았습니다.
- eligibility: conflict — 구조 추출 범위: 명시적 자격 절을 탐지해 조건별 후보를 구조화했습니다. 자격 후보 309건을 검증하고 범위 밖 후보 41건을 분리했습니다. 이 표시는 문서 구간 추출 상태이며 자격 충족이나 법적 적합 판정이 아닙니다. 공동수급·예외의 적용 및 제출 증빙은 담당자 확인 대상으로 남깁니다.
- schedule: conflict — 일정 후보 누락, 원문 근거, 충돌 또는 날짜 해석 확인이 남았습니다.
- 보완 4: 원문 충돌 또는 담당자 판단이 필요한 항목

## 보고서 검증

검사 범위: 구조화 데이터 일치·근거 보존 검사. 자연어 전체의 의미·원문 진위·입찰 자격 확정은 범위 밖.

- schema / passed: 기존 분석·보고서 모델 형식 확인
- project\_summary / passed: project\_summary: 앞 단계 결과와 보고서 상세 값·근거 대조
- basic\_info / passed: basic\_info: 앞 단계 결과와 보고서 상세 값·근거 대조
- eligibility\_requirements / passed: eligibility\_requirements: 앞 단계 결과와 보고서 상세 값·근거 대조
- company\_analysis / passed: company\_analysis: 앞 단계 결과와 보고서 상세 값·근거 대조
- market\_analysis / passed: market\_analysis: 앞 단계 결과와 보고서 상세 값·근거 대조
- agent23\_transfer / passed: T2·T3 평가 결과의 보고서 상세 전달 일치
- agent23\_evidence / needs\_review: T2·T3 근거 평가 상태: needs\_review
- g2b\_overview / passed: 보고서 개요의 나라장터 발주기관·입찰 마감과 공고 조회값 대조
- summary\_budget / passed: 요약 보고서의 사업규모 금액과 T1 사업금액 대조
- budget\_citation / passed: 사업금액 근거 문서·페이지·발췌 보존 확인
- budget\_evidence / needs\_review: 사업금액 또는 원문 페이지·발췌 확인 필요
- t3\_candidates / passed: 공고 출처·유사사업 후보·미확인 사항을 원래 T3 결과와 대조
- market\_evidence / needs\_review: 유사사업 후보의 원문 범위와 낙찰정보 연결 여부는 확인이 필요합니다.
- t15\_gate / needs\_review: 담당자 승인 후 진행했으나 미확인 항목은 유지됩니다.
- company\_evidence / needs\_review: 회사 분석의 담당자 확인사항·근거 한계가 남아 있습니다.
- company\_matches / needs\_review: 회사 요건별 판단·증빙에 확인이 필요한 항목이 있습니다.
- report\_sections / passed: 필수 요약 영역 누락 검사
- source\_references / passed: 보고서 참조 식별자 검사. 실제 debug 파일 저장·존재 여부는 아직 검사하지 않습니다.

- 전체 결과: [state.json](state.json)
- 항목별 검사: [report_validation.json](report_validation.json)
