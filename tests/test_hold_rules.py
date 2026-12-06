"""보류 규칙: 법적 참가자격 미확인만 보류(사유 명시), 기술·인력 확인 필요는 조건부 Go."""
import os
from pathlib import Path

import pytest

from bid_review.agent04_report import ReportWriter
from bid_review.models import (CapabilityMatchingResult, EligibilityRequirement, Evidence, FitScore, MarketResearchResult,
                               MatchStatus, RequirementMatch, RFPAnalysisResult, StructuredRequirement)
from bid_review.settings import PROJECT_ROOT, default_company_path, resolve_company_path


def match(rid: str, status: MatchStatus) -> RequirementMatch:
    return RequirementMatch(requirement_id=rid, status=status, gap_or_check_item="-", score=0, score_rationale="-")


def write(legal: MatchStatus, staffing: MatchStatus = MatchStatus.MET, **rfp_fields):
    rfp = RFPAnalysisResult(
        eligibility_requirements=[EligibilityRequirement(name="나라장터 경쟁입찰참가자격 등록", details="나라장터 경쟁입찰참가자격 등록 업체",
                                                         evidence=Evidence(document="rfp.pdf"))],
        staffing_requirements=[StructuredRequirement(id="STAFF-001", requirement_text="PM 정보관리기술사", mandatory=True, source_page=1, source_excerpt="PM 정보관리기술사")],
        **rfp_fields)
    capability = CapabilityMatchingResult(eligibility_matches=[match("ELIG-001", legal)],
                                          requirement_matches=[match("STAFF-001", staffing)],
                                          staffing_matches=[match("STAFF-001", staffing)],
                                          fit_score=FitScore(value=50, formula="-"))
    return ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, capability, MarketResearchResult())


def test_legal_unconfirmed_is_hold_with_named_item() -> None:
    report = write(MatchStatus.NEEDS_REVIEW)
    assert report.decision_status.value == "보류"
    assert report.decision_label == "보류-법적 참가자격(나라장터 경쟁입찰참가자격 및 관련 등록 요건) 확인 필요"


def test_notice_unconfirmed_is_hold_with_reason() -> None:
    missing = write(MatchStatus.MET, market_research_allowed=False, analysis_scope="rfp_only")
    assert missing.decision_label == "보류-입찰공고문 미제출. 입찰공고문 제출 필요"
    unreadable = write(MatchStatus.MET, market_research_allowed=False, analysis_scope="notice_and_rfp")
    assert unreadable.decision_label.startswith("보류-입찰공고문 원문 읽기 오류")


def test_gate_holds_name_the_file_problem() -> None:
    writer = ReportWriter({"minimum_project_amount_krw": 0})
    assert writer.write_quality_gate_hold(RFPAnalysisResult()).decision_label.startswith("보류-제안요청서 원문 읽기 오류")
    assert writer.write_notice_gate_hold(RFPAnalysisResult()).decision_label.startswith("보류-입찰공고문 원문 읽기 오류")


@pytest.mark.parametrize("status", [MatchStatus.NEEDS_REVIEW, MatchStatus.PARTIAL])
def test_staffing_unconfirmed_or_partial_is_conditional(status) -> None:
    report = write(MatchStatus.MET, staffing=status)
    assert report.decision_status.value == "조건부 Go" and report.decision_label == "조건부 Go"
    assert "기술·인력" in report.executive_summary


def test_clear_unmet_stays_no_go() -> None:
    assert write(MatchStatus.UNMET).decision_status.value == "No-Go"
    assert write(MatchStatus.MET, staffing=MatchStatus.UNMET).decision_status.value == "No-Go"


def test_company_path_default_works_from_any_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)  # 실행 위치와 무관
    monkeypatch.delenv("BID_REVIEW_COMPANY_PATH", raising=False)
    assert default_company_path() == (PROJECT_ROOT / "data/company/company").resolve()
    assert resolve_company_path(None) == default_company_path()


def test_company_path_env_and_explicit(tmp_path, monkeypatch) -> None:
    custom = tmp_path / "company.json"
    custom.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BID_REVIEW_COMPANY_PATH", str(custom))
    assert default_company_path() == custom.resolve()
    with pytest.raises(FileNotFoundError):
        resolve_company_path(tmp_path / "missing.json")
