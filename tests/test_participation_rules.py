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
