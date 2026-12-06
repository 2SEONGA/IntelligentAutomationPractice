"""참가 조건 분류·판정 세부 규칙."""
import yaml

from bid_review.participation import _performance, _region, _required_amount, _rule_for
from bid_review.rag.verification import T15Verifier, VerificationCheck, VerificationStatus as S, VerifiedClaim
from bid_review.settings import PROJECT_ROOT

RULES = yaml.safe_load((PROJECT_ROOT / "config/participation.yaml").read_text(encoding="utf-8"))["rules"]


def rule(text: str) -> str | None:
    found = _rule_for(text, RULES)
    return found["id"] if found else None


def test_pledge_wins_over_joint_venture_and_certification_is_narrow() -> None:
    assert rule("입찰자는 서약서를 제출하여야 하며 공동수급체 구성원도 같습니다") == "pledge"
    assert rule("공동이행방식으로만 입찰참여가 가능합니다") == "joint_venture"
    assert rule("ISO 27001 인증을 보유한 업체") == "certification"
    assert rule("본인 인증 후 전자입찰서를 제출합니다") is None, "인증 단어만으로는 인증 조건이 아님"


def test_region_understands_city_level() -> None:
    facts = {"qualifications": {"region": {"value": "경기도 과천시 갈현동"}}}
    assert _region(["과천시에 주된 영업소를 둔 업체"], facts)[0] == "충족"
    assert _region(["부산광역시에 주된 영업소를 둔 업체"], facts)[0] == "미충족"


def test_performance_uses_amount_before_isang() -> None:
    text = "사업금액 80억원인 본 사업과 관련해 최근 3년간 단일 사업 20억원 이상 수행 실적이 있는 자"
    assert _required_amount(text) == 2_000_000_000
    assert _required_amount("수행 실적이 있는 자") is None
    awards = {"qualifications": {"recent_awards": {"count": 3, "max_amount_krw": 3_000_000_000}}}
    assert _performance([text], awards)[0] == "충족"


def test_notice_date_compares_time_when_both_have_it() -> None:
    def claim():
        return VerifiedClaim(category="schedule", field="proposal_deadline", status=S.HUMAN_REVIEW, checks=[VerificationCheck(
            check_id="notice_pdf_extraction", label="-", status=S.HUMAN_REVIEW, detail="-")])
    same_day_other_time = claim()
    T15Verifier._settle_notice_date(same_day_other_time, ["2026-12-30T14:00"], {"bidClseDt": "2026-12-30 10:00"})
    assert same_day_other_time.checks[0].status == S.HUMAN_REVIEW
    date_only = claim()
    T15Verifier._settle_notice_date(date_only, ["2026-12-30"], {"bidClseDt": "2026-12-30 10:00"})
    assert date_only.checks[0].status == S.CONFIRMED


def test_industry_code_must_match_exactly() -> None:
    from bid_review.participation import _industry
    only_1426 = {"qualifications": {"industries": [{"name": "소프트웨어사업자(패키지소프트웨어개발.공급사업)", "code": "1426", "valid": True}]}}
    both = {"qualifications": {"industries": [*only_1426["qualifications"]["industries"],
                                              {"name": "소프트웨어사업자(컴퓨터관련서비스사업)", "code": "1468", "valid": True}]}}
    text = ["[소프트웨어사업자(컴퓨터관련서비스사업)(1468)] 업종을 등록한 자"]
    assert _industry(text, only_1426)[0] == "미충족", "같은 소프트웨어사업자라도 업종코드가 다르면 미충족"
    status, basis, _ = _industry(text, both)
    assert status == "충족" and "컴퓨터관련서비스사업" in basis


def test_rfp_eligibility_sentences_from_real_rfp_are_classified() -> None:
    """상수도관 RFP 4쪽 참가자격 문장(공고문 없이 올린 건)."""
    assert rule("국가종합전자조달시스템 나라장터에 입찰참가자격 등록을 완료한 자") == "g2b_registration"
    assert rule("「국가를 당사자로 하는 계약에 관한 법률 시행령」 제12조 및 같은 법 시행규칙 제14조에 따른 입찰참가자격을 갖춘 자") == "g2b_registration"
    assert rule("「소프트웨어진흥법」 제58조 및 같은법 시행령 제53조의 규정에 의거 소프트웨어사업자(컴퓨터관련서비스사업)등록을 필한 업체") == "industry_registration"
    assert rule("「중소기업기본법」 제2조에 따른 중소기업자로서, 「중소기업 범위 및 확인에 관한 규정」에 따라 발급된 중소기업확인서를 소지한 업체") == "firm_size"


def test_sme_only_is_unmet_for_non_sme_and_reason_is_explained() -> None:
    from bid_review.participation import _firm_size
    text = "「중소기업기본법」 제2조에 따른 중소기업자로서 중소기업확인서를 소지한 업체"
    status, basis, _ = _firm_size(text, {"sme": False}, 107_000_000, 4_000_000_000)
    assert status == "미충족" and "중소기업이 아님" in basis
    status, basis, _ = _firm_size("대기업 참여 제한 사업임", {"sme": False}, 107_000_000, 4_000_000_000)
    assert status == "미충족" and "SW진흥법 제48조" in basis
    assert _firm_size("대기업 참여 제한 사업임", {"sme": True}, 107_000_000, 4_000_000_000)[0] == "충족"


def test_rationale_names_rule_decisive_reason_and_what_would_change() -> None:
    from bid_review.agent04_report import build_rationale, t15_plain
    from bid_review.models import DecisionStatus, ParticipationCondition, ParticipationResult
    cond = ParticipationCondition(id="firm_size", label="기업 규모 제한", category="법적 필수", status="미충족",
                                  basis="중소기업만 참여 가능", texts=["중소기업확인서를 소지한 업체"], pages=[4], documents=["rfp_pdf"])
    ok = ParticipationCondition(id="g2b_registration", label="나라장터 입찰참가자격 등록", category="법적 필수", status="충족",
                                basis="등록 확인", texts=["나라장터 등록"], pages=[4], documents=["rfp_pdf"])
    result = ParticipationResult(decision="No-Go", summary="-", conditions=[cond, ok], unmet=["기업 규모 제한"])
    lines = build_rationale(DecisionStatus.NO_GO, result, preliminary=True)
    assert lines[0].startswith("[판정 규칙]")
    assert any(l.startswith("[결정적 이유] 기업 규모 제한 미충족") and "제안요청서 4쪽" in l for l in lines)
    assert any(l.startswith("[법적 필수 · 충족] 나라장터") for l in lines)
    assert lines[-1].startswith("[판정이 바뀌려면]")
    assert t15_plain(["amount: retrieve_more — 후보 누락"]) == ["사업금액: 문서에서 값을 다 찾지 못했거나 문서끼리 값이 다름"]
