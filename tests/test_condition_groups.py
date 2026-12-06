"""조건 분류와 판정 통일: 보고서 판정은 체크리스트 하나로 정한다."""
from bid_review.agent04_report import ReportWriter, report_markdown
from bid_review.models import (CapabilityMatchingResult, FitScore, MarketResearchResult, MatchStatus,
                               RequirementMatch, RFPAnalysisResult)

EOK = 100_000_000


def match(status: MatchStatus, rid: str = "E1") -> RequirementMatch:
    return RequirementMatch(requirement_id=rid, status=status, gap_or_check_item="-", score=0, score_rationale="-")


def capability(legal: MatchStatus, staffing: MatchStatus = MatchStatus.MET) -> CapabilityMatchingResult:
    return CapabilityMatchingResult(eligibility_matches=[match(legal)], staffing_matches=[match(staffing, "P1")],
                                    fit_score=FitScore(value=50, formula="-"))


def core_review(budget: int = 50 * EOK) -> dict:
    """K2(대기업 참여 하한)·K3(공동수급)를 나라장터 확인값으로 충족시키는 T1.5 결과."""
    return {"verification": {"categories": {
                "amount": {"claims": [{"category": "amount", "field": "g2b_crosscheck_budget_krw", "status": "confirmed"}]},
                "eligibility": {"claims": [{"category": "eligibility", "field": "g2b_joint_contract",
                                            "claim": "(없음)공동수급불허", "status": "confirmed"}]}}},
            "g2b_notice_lookup": {"notice": {"asignBdgtAmt": str(budget), "presmptPrce": ""}}}


def write(cap: CapabilityMatchingResult, market: MarketResearchResult | None = None, core: dict | None = None, **rfp_fields):
    rfp = RFPAnalysisResult(**rfp_fields)
    return ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, cap, market or MarketResearchResult(), core_review=core)


def test_required_unmet_is_no_go_and_unconfirmed_holds() -> None:
    assert write(capability(MatchStatus.UNMET), core=core_review()).decision_status.value == "No-Go"
    assert write(capability(MatchStatus.MET, staffing=MatchStatus.UNMET), core=core_review()).decision_status.value == "No-Go", \
        "K4 필수 인증·인력 미충족도 필수 참가 조건 미충족"
    assert write(capability(MatchStatus.NEEDS_REVIEW), core=core_review()).decision_status.value == "보류"
    assert write(capability(MatchStatus.MET), market_research_allowed=False, core=core_review()).decision_status.value == "보류", \
        "공고문 미확인(입찰 가능 여부 미확인)은 보류"


def test_without_g2b_crosscheck_k2_k3_hold_with_actions() -> None:
    report = write(capability(MatchStatus.MET))
    assert report.decision_status.value == "보류"
    assert any(action.startswith("K2") for action in report.next_actions), "보류를 푸는 확인 방법을 다음 조치로"


def test_required_ok_uses_checklist_score_band() -> None:
    report = write(capability(MatchStatus.MET), MarketResearchResult(unknown_items=["나라장터 API 조회 실패"]), core=core_review())
    # 점수 항목이 모두 확인 필요(발주기관·사업명·금액 없음) → 점수로 권고할 수 없어 사업본부장 검토 = 조건부 Go
    assert report.decision_status.value == "조건부 Go"
    assert set(report.condition_groups) == {"필수 참가 조건", "판단 조건", "기타 조건"}
    assert report.condition_groups["필수 참가 조건"][0].startswith("K1 법적 입찰참가자격: 충족")
    assert any("제출 서류" in line for line in report.condition_groups["기타 조건"])


def test_markdown_shows_groups() -> None:
    cap = capability(MatchStatus.MET)
    rfp, market = RFPAnalysisResult(), MarketResearchResult()
    report = ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, cap, market)
    text = report_markdown(report, rfp, cap, market)
    assert "### 조건 분류" in text and "**필수 참가 조건** (K1~K4 · 미충족이면 No-Go, 확인 필요면 보류)" in text
    assert "**판단 조건** (보고서 고려 사항)" in text
