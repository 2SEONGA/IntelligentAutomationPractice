"""RAG 검색 결과가 판단에 쓰이는지: 기술·역량은 부분 충족까지 올리고, 참가자격·인력은 바꾸지 않는다."""
from __future__ import annotations

from bid_review.agent02_match import COMPANY_MIN_SCORE, CapabilityMatcher
from bid_review.models import (CompanyProfile, EligibilityRequirement, Evidence, MandatoryStatus, MatchStatus,
                               Requirement, RetrievedCompanyEvidenceCandidate, ReviewStatus, RFPAnalysisResult,
                               StructuredRequirement)
from bid_review.settings import load_settings


def candidate(record_id="CAP-TECH-002", score=0.52, method="키워드+의미 검색", level="official_website"):
    return RetrievedCompanyEvidenceCandidate(record_id=record_id, title="시스템 통합·데이터 전환 역량", record_type="business_capability",
                                             excerpt="ETL·CDC·데이터 품질", evidence_level=level, retrieval_method=method,
                                             semantic_score=score)


def evidence() -> Evidence:
    return Evidence(document="rfp.pdf", source_document="rfp_pdf", pdf_page=9, section="요구사항", excerpt="데이터 이관")


def rfp() -> RFPAnalysisResult:
    return RFPAnalysisResult(
        requirements=[Requirement(id="DAR-001", category="데이터 요구사항", name="초정밀 수문 데이터 이관",
                                  details="초정밀 수문 데이터 이관", mandatory_status=MandatoryStatus.REQUIRED,
                                  evidence=evidence(), review_status=ReviewStatus.COMPLETE)],
        eligibility_requirements=[EligibilityRequirement(name="소프트웨어사업자 등록", details="소프트웨어사업자 등록 업체",
                                                         evidence=evidence(), review_status=ReviewStatus.COMPLETE)],
        staffing_requirements=[StructuredRequirement(id="STAFF-001", requirement_text="PM 정보관리기술사", mandatory=True,
                                                     source_page=9, source_excerpt="PM 정보관리기술사")])


def analyze(candidates_by_id):
    return CapabilityMatcher(load_settings()).analyze(rfp(), CompanyProfile(), retrieved_candidates_by_requirement=candidates_by_id)


def test_rag_candidate_raises_capability_to_partial_with_record_and_score() -> None:
    base = analyze({})
    assert base.requirement_matches[0].status == MatchStatus.NEEDS_REVIEW, "직접 근거 없음 → 확인 필요"
    result = analyze({"DAR-001": [candidate()]})
    match = result.requirement_matches[0]
    assert match.status == MatchStatus.PARTIAL, "충족이 아니라 부분 충족까지만"
    assert "CAP-TECH-002(0.52)" in match.rag_effect and "CAP-TECH-002(0.52)" in match.gap_or_check_item
    assert "부분 충족" in match.score_rationale
    assert result.fit_score.value > base.fit_score.value, "점수에도 반영"


def test_weak_or_unofficial_keyword_candidates_do_not_change_status() -> None:
    weak = candidate(score=COMPANY_MIN_SCORE - 0.01, method="의미 검색")
    keyword_only = candidate(score=None, method="SQLite FTS5 키워드 검색")
    unofficial = candidate(score=None, method="키워드+의미 검색", level="inferred_from_awards")
    for c in (weak, keyword_only, unofficial):
        match = analyze({"DAR-001": [c]}).requirement_matches[0]
        assert match.status == MatchStatus.NEEDS_REVIEW and match.rag_effect.startswith("담당자 확인 후보")


def test_eligibility_and_staffing_are_not_changed_by_rag() -> None:
    result = analyze({"ELIG-001": [candidate()], "STAFF-001": [candidate()]})
    assert all(m.status != MatchStatus.PARTIAL or not (m.rag_effect or "").startswith("확인 필요 →")
               for m in result.eligibility_matches + result.staffing_matches)
    assert all(not (m.rag_effect or "").startswith("확인 필요 →") for m in result.eligibility_matches + result.staffing_matches)


def test_rag_usage_table_covers_t15_t2_t3() -> None:
    from bid_review.rag.rag_usage import build_rag_usage, rag_usage_markdown
    state = {
        "verification": {"categories": {"amount": {"claims": [{"field": "budget_krw", "status": "confirmed"}]}}},
        "t15_retrieval_log": [{"round": 1, "targets": [
            {"category": "amount", "field": "budget_krw", "before": "retrieve_more", "after": "confirmed",
             "queries": ["사업 금액"], "chunks": [{"chunk_id": "c1", "document_type": "notice_pdf", "page": 3}]}]}],
        "rfp": {"requirements": [{"id": "DAR-001", "name": "데이터 이관"}]},
        "company_evidence_candidates": {"DAR-001": [{"record_id": "CAP-TECH-002", "semantic_score": 0.52}]},
        "capability": {"requirement_matches": [{"requirement_id": "DAR-001", "score": 0.5,
                                                "rag_effect": "확인 필요 → 부분 충족 (RAG 근거 CAP-TECH-002(0.52))"}]},
        "similar_projects": [{"notice_id": "R26BK0001", "title": "상수도 GIS", "similarity": 0.61}],
        "t3_query": "상수도 GIS 분석",
    }
    rows = build_rag_usage(state)
    stages = [r["stage"] for r in rows]
    assert stages == ["T1.5 추가 검색 1회차", "T2 회사 RAG", "T3 유사 사업"]
    assert rows[0]["query"] == "사업 금액"
    assert rows[0]["effect"].endswith("근거 부족 → 확인 완료") and "notice_pdf p.3" in rows[0]["found"]
    assert "부분 충족" in rows[1]["effect"] and "CAP-TECH-002(0.52)" in rows[1]["found"]
    assert "S5" in rows[2]["used_for"]
    md = "\n".join(rag_usage_markdown(rows))
    assert "RAG 검색 근거 → 판단 반영" in md and md.count("\n| T") == 3


def test_t15_rows_are_per_target() -> None:
    """대상마다 질의·찾은 청크·전후 상태가 다르게 표시된다(예전: 회차 전체 질의 앞 2개를 모든 행에 붙임)."""
    from bid_review.rag.rag_usage import build_rag_usage
    log = [{"round": 1, "targets": [
        {"category": "amount", "field": "budget_krw", "before": "retrieve_more", "after": "human_review",
         "queries": ["사업금액", "배정예산"], "chunks": [{"chunk_id": "a", "document_type": "rfp_pdf", "page": 3}]},
        {"category": "schedule", "field": "bid_deadline", "before": "retrieve_more", "after": "retrieve_more",
         "queries": ["입찰 마감"], "chunks": []}]}]
    rows = build_rag_usage({"t15_retrieval_log": log})
    assert [r["query"] for r in rows] == ["사업금액 / 배정예산", "입찰 마감"]
    assert rows[0]["found"] == "rfp_pdf p.3" and rows[1]["found"] == "찾은 청크 없음"
    assert "근거 부족 → 근거 찾음·담당자 확인" in rows[0]["effect"] and rows[1]["effect"].startswith("찾은 근거 없음")
