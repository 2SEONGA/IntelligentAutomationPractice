"""조건 분류: 필수 참가 조건만 보류 사유, 판단·기타 조건은 보고서 고려 사항."""
from bid_review.agent04_report import ReportWriter, report_markdown
from bid_review.models import (CapabilityMatchingResult, FitScore, MarketResearchResult, MatchStatus,
                               RequirementMatch, RFPAnalysisResult)


def match(status: MatchStatus, rid: str = "E1") -> RequirementMatch:
    return RequirementMatch(requirement_id=rid, status=status, gap_or_check_item="-", score=0, score_rationale="-")


def capability(legal: MatchStatus, staffing: MatchStatus = MatchStatus.MET) -> CapabilityMatchingResult:
    return CapabilityMatchingResult(eligibility_matches=[match(legal)], staffing_matches=[match(staffing, "P1")],
                                    fit_score=FitScore(value=50, formula="-"))


def write(cap: CapabilityMatchingResult, market: MarketResearchResult | None = None, **rfp_fields):
    rfp = RFPAnalysisResult(**rfp_fields)
    return ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, cap, market or MarketResearchResult())


def test_required_unmet_is_no_go_and_unconfirmed_holds() -> None:
    assert write(capability(MatchStatus.UNMET)).decision_status.value == "No-Go"
    assert write(capability(MatchStatus.NEEDS_REVIEW)).decision_status.value == "보류"
    assert write(capability(MatchStatus.MET), market_research_allowed=False).decision_status.value == "보류", \
        "공고문 미확인(입찰 가능 여부 미확인)도 필수 참가 조건 미충족"


def test_judgment_conditions_do_not_hold() -> None:
    report = write(capability(MatchStatus.MET, staffing=MatchStatus.UNMET),
                   MarketResearchResult(unknown_items=["나라장터 API 조회 실패"]))
    assert report.decision_status.value == "조건부 Go"
    assert set(report.condition_groups) == {"필수 참가 조건", "판단 조건", "기타 조건"}
    assert any(line.startswith("투입인력: 미충족") for line in report.condition_groups["판단 조건"])
    assert any("제출 서류" in line for line in report.condition_groups["기타 조건"])


def test_markdown_shows_groups() -> None:
    cap = capability(MatchStatus.MET)
    rfp, market = RFPAnalysisResult(), MarketResearchResult()
    report = ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, cap, market)
    text = report_markdown(report, rfp, cap, market)
    assert "### 조건 분류" in text and "**필수 참가 조건** (미충족이면 No-Go, 확인 필요면 보류)" in text
    assert "**판단 조건** (보고서 고려 사항)" in text
