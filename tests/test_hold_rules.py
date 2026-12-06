"""보류 규칙: 법적 참가자격 미확인만 보류(사유 명시), 기술·인력 확인 필요는 조건부 Go."""
import json
import os
from pathlib import Path

import pytest

from bid_review.agent04_report import ReportWriter
from bid_review.models import (CapabilityMatchingResult, EligibilityRequirement, Evidence, FitScore, MarketResearchResult,
                               MatchStatus, RequirementMatch, RFPAnalysisResult, StructuredRequirement)
from bid_review.settings import PROJECT_ROOT, default_company_path, resolve_company_path


def match(rid: str, status: MatchStatus) -> RequirementMatch:
    return RequirementMatch(requirement_id=rid, status=status, gap_or_check_item="-", score=0, score_rationale="-")


NOTICE_SECTION = "3. 입찰참가자격"
CONDITIONS = [
    "[소프트웨어사업자(컴퓨터관련서비스사업)(1468)] 업종을 등록한 자",
    "「국가를 당사자로 하는 계약에 관한 법률」 시행령 제76조에 의한 부정당업자로 제재를 받지 아니한 자",
    "매출액 8천억 이상인 대기업인 소프트웨어사업자는 본 입찰에 참여할 수 없습니다.",
]
QUALIFIED = {"qualifications": {
    "industries": [{"name": "소프트웨어사업자(컴퓨터관련서비스사업)", "code": "1468", "valid": True}],
    "sanction": {"status": "없음", "source": "g2b_api", "detail": "2026-12-06"}},
    "records": [{"id": "F", "revenue_krw": 572026600945, "financial_basis": "연결재무제표 기준, 2025년 12월 말"}]}


def write(tmp_path, profile=QUALIFIED, staffing: MatchStatus = MatchStatus.MET, extra=(), t15=None, **rfp_fields):
    company = tmp_path / "company.json"
    company.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
    rfp_fields.setdefault("market_research_allowed", True)
    rfp_fields.setdefault("analysis_scope", "notice_and_rfp")
    rfp = RFPAnalysisResult(
        eligibility_requirements=[EligibilityRequirement(name=text[:20], details=text, evidence=Evidence(
            document="notice.pdf", source_document="notice_pdf", pdf_page=3, section=NOTICE_SECTION)) for text in [*CONDITIONS, *extra]],
        staffing_requirements=[StructuredRequirement(id="STAFF-001", requirement_text="PM 정보관리기술사", mandatory=True, source_page=1, source_excerpt="PM 정보관리기술사")],
        **rfp_fields)
    capability = CapabilityMatchingResult(requirement_matches=[match("STAFF-001", staffing)],
                                          staffing_matches=[match("STAFF-001", staffing)],
                                          fit_score=FitScore(value=50, formula="-"))
    return ReportWriter({"minimum_project_amount_krw": 0}).write(rfp, capability, MarketResearchResult(),
                                                                 company_path=company, t15_conditions=t15)


def test_all_legal_met_is_go(tmp_path) -> None:
    report = write(tmp_path)
    assert report.decision_status.value == "Go", report.executive_summary
    assert [c.status for c in report.participation.conditions if c.category == "법적 필수"] == ["충족"] * 3


def test_legal_unknown_is_hold_naming_the_condition(tmp_path) -> None:
    report = write(tmp_path, profile={"qualifications": {"industries": QUALIFIED["qualifications"]["industries"]}})
    assert report.decision_status.value == "보류"
    assert report.decision_label == "보류-법적 참가자격(결격 사유(부정당제재 등), 기업 규모 제한) 담당자 확인 필요"


def test_legal_unmet_is_no_go(tmp_path) -> None:
    profile = {**QUALIFIED, "qualifications": {**QUALIFIED["qualifications"],
                                                "industries": [{"name": "정보통신공사업", "code": "0036", "valid": True}]}}
    report = write(tmp_path, profile=profile)
    assert report.decision_status.value == "No-Go" and report.participation.unmet == ["업종·면허 등록"]


def test_securable_conditions_are_conditional(tmp_path) -> None:
    joint = write(tmp_path, extra=["본 사업은 공동수급체를 구성하여야 입찰에 참가할 수 있습니다."])
    assert joint.decision_status.value == "조건부 Go" and "공동수급(공동이행) 구성" in joint.executive_summary
    # '공동수급체를 구성하여 참가하는 경우 공동이행방식으로만'은 구성 방식 제한이지 구성 의무가 아니다
    method_only = write(tmp_path, extra=["공동수급체를 구성하여 입찰에 참가하는 경우 공동이행방식으로만 입찰참여가 가능합니다."])
    assert "공동수급(공동이행) 구성" not in method_only.executive_summary
    optional = write(tmp_path, extra=["공동수급은 공동이행방식 또는 분담이행방식으로 할 수 있습니다."])
    assert optional.decision_status.value == "Go", "공동수급이 선택이면 조건부 Go 사유가 아님"
    pledge = write(tmp_path, extra=["입찰자는 시행령 제12조제3항 각 호에 해당하지 아니한다는 서약서를 제출하여야 합니다."])
    assert pledge.decision_status.value == "Go", "서약서 제출만으로는 조건부 Go가 아님"


def test_vat_condition_from_t15_is_conditional(tmp_path) -> None:
    report = write(tmp_path, t15=["세금 포함 유무 확인 필요"])
    assert report.decision_status.value == "조건부 Go" and "세금 포함 유무 확인 필요" in report.executive_summary


def test_notice_unconfirmed_is_hold_with_reason(tmp_path) -> None:
    missing = write(tmp_path, market_research_allowed=False, analysis_scope="rfp_only")
    assert missing.decision_label == "보류-입찰공고문 미제출. 입찰공고문 제출 필요"
    unreadable = write(tmp_path, market_research_allowed=False, analysis_scope="notice_and_rfp")
    assert unreadable.decision_label.startswith("보류-입찰공고문 원문 읽기 오류")


def test_gate_holds_name_the_file_problem() -> None:
    writer = ReportWriter({"minimum_project_amount_krw": 0})
    assert writer.write_quality_gate_hold(RFPAnalysisResult()).decision_label.startswith("보류-제안요청서 원문 읽기 오류")
    assert writer.write_notice_gate_hold(RFPAnalysisResult()).decision_label.startswith("보류-입찰공고문 원문 읽기 오류")


@pytest.mark.parametrize("status", [MatchStatus.NEEDS_REVIEW, MatchStatus.PARTIAL, MatchStatus.UNMET])
def test_staffing_gaps_are_conditional(tmp_path, status) -> None:
    """인력은 마감 전까지 충원·확약할 수 있어 미충족이어도 조건부 Go."""
    report = write(tmp_path, staffing=status)
    assert report.decision_status.value == "조건부 Go" and report.decision_label == "조건부 Go"


def test_company_path_default_works_from_any_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)  # 실행 위치와 무관
    monkeypatch.delenv("BID_REVIEW_COMPANY_PATH", raising=False)
    import bid_review.settings as settings_module
    real = settings_module.load_settings
    # 이 PC에 자동 갱신 파일이 있든 없든 같은 결과가 나오도록, 자동 갱신 파일이 없는 경우를 고정한다
    monkeypatch.setattr(settings_module, "load_settings", lambda *a, **k: {**real(*a, **k), "company_generated_file": str(tmp_path / "none.json")})
    assert default_company_path() == (PROJECT_ROOT / "data/company/company").resolve()
    assert resolve_company_path(None) == default_company_path()


def test_company_path_env_and_explicit(tmp_path, monkeypatch) -> None:
    custom = tmp_path / "company.json"
    custom.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BID_REVIEW_COMPANY_PATH", str(custom))
    assert default_company_path() == custom.resolve()
    with pytest.raises(FileNotFoundError):
        resolve_company_path(tmp_path / "missing.json")


def test_search_resolves_missing_condition_before_hold(tmp_path, monkeypatch) -> None:
    """정보 없음 조건을 검색으로 확인하면 보류 대신 그 결과로 판정한다."""
    from bid_review import evidence_search
    monkeypatch.setattr(evidence_search, "cache_path", lambda: tmp_path / "verified.json")

    class Judge:
        def __call__(self, prompt, domains):
            ok = "결격 사유" in prompt
            return ('{"status": "met", "evidence": "제재 기록 없음", "sources": []}' if ok else '{"status": "unclear"}',
                    ["https://www.g2b.go.kr/x"])
    original = evidence_search.EvidenceResolver.__init__

    def init(self, profile_path, **kwargs):
        original(self, profile_path, web_judge=Judge(), rag_search=lambda q: [])
    monkeypatch.setattr(evidence_search.EvidenceResolver, "__init__", init)
    profile = {"qualifications": {"industries": QUALIFIED["qualifications"]["industries"]}, "records": QUALIFIED["records"]}
    report = write(tmp_path, profile=profile)
    assert report.decision_status.value == "Go", report.executive_summary
    resolved = next(c for c in report.participation.conditions if c.id == "disqualification")
    assert resolved.status == "충족" and resolved.source.startswith("웹 검색")


def test_revenue_threshold_ignores_project_amount_in_same_sentence() -> None:
    """'사업금액 40억원 이상 80억원 미만 … 매출액 8천억 이상 대기업 참여 불가'에서 기준은 8천억."""
    from bid_review.participation import _firm_size
    text = ("이 사업은 사업금액이 40억원 이상 80억원 미만인 사업으로서 「중소 소프트웨어사업자의 사업 참여 지원에 관한 지침」에 따라 "
            "매출액 8천억 이상인 대기업인 소프트웨어사업자는 본 입찰에 참여할 수 없습니다.")
    facts = {"revenue_krw": 572026600945, "sme": False, "mutual_investment_restricted": False}
    status, basis, _ = _firm_size(text, facts, 8_156_000_000, 4_000_000_000)
    assert status == "충족" and "8,000억" in basis
    assert _firm_size(text, {**facts, "revenue_krw": 900_000_000_000}, 8_156_000_000, 4_000_000_000)[0] == "미충족"
