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


def test_non_requirements_are_not_technical_requirements() -> None:
    """실적 평가 기준·계약 조건·서약서·평가표는 기술 요구사항이 아니다. 고유번호가 붙은 상세 요구사항은 그대로 둔다."""
    from bid_review.agent01_rfp import non_requirement_reason as why
    assert why("라. 국외의 공공기관, 민간기업 등이 발주한 경우 가목 및 나목을 준용하되, 공공 기관 이외의 납품실적은 "
               "이를 공증하거나 해당국가의 상공회의소 또는 해당국 가에 주재하는 대한민국 공관의 확인을 받은 경우") == "실적 평가·인정 기준"
    assert why("마. 이행실적에 대한 입증책임은 입찰자가 부담하며 의무를 다하지 아니하여 실적확 인이 어려운 경우에는 실적으로 인정하지 않는다.")
    assert why("다. 성과품 및 산출물 일체에 대한 지식재산권은 발주기관과 사업수행자가 공동 소유") == "계약 조건(지식재산권 등)"
    assert why("1. 본인은 사업수행 중 취득한 모든 자료를 반납 및 파기 하였으며") == "서약서·확인서 서식"
    assert why("1. 장시간장애 위약금 = 정보시스템 유지관리비 × (1/전체 계약일수)").startswith("서비스수준")
    assert why("기능 | SFR-001 | GIS 관리 | 기능 | SFR-002 | 영상 관리 | 기능 | SFR-003 | 위치정보").startswith("요구사항 총괄표")
    # 진짜 요구사항은 남는다
    assert why("요구사항 고유번호 | PSR-001 요구사항 명칭 | 운영 안정화 … 세부내용 | 하자보수 기간 중 지원") is None
    assert why("SER-004 요구사항 명 자료 관리 계약상대자는 수집된 모든 기록을 보관") is None
    assert why("ㅇ 관리자 기능: 문항·배점·판정 기준 관리, 회원·증빙 관리") is None
    assert why("4. 사업자는 사업 최종 산출물에 대해 정보보안전문가 또는 전문보안 점검 도구를 활용하여 보안약점을 점검") is None
    assert why("- 하자보수기간 내에 DB구조가 변경된 경우, 변경 내용으로 재작성하여 제출해야 함") is None


def test_misreadings_found_in_local_test_cases() -> None:
    """LT-02·04·06·07·08, 에듀넷에서 잘못 읽던 문장."""
    from bid_review.participation import _firm_size, _industry, _split_bullets
    assert rule("직접생산확인증명서, 중소기업확인서 각 1부") != "firm_size", "제출서류 목록은 중소기업 제한이 아님"
    assert rule("「중소기업 범위 및 확인에 관한 규정」제6조에 따른 중소기업확인서를 발급받고 공공구매종합정보망에 등재된 경우로서") != "firm_size", "가점 조건"
    assert rule("사업자(부과대상자)는 수요기관의 위약금 부과 결정에 대한 이의가 있는 경우") != "industry_registration"
    assert rule("신원을 확인하니 반드시 신분증(주민등록증, 운전면허증, 여권 등)을 지참") != "industry_registration"
    edunet = "본 사업은 20억원 이상 40억원 미만인 사업(유지관리 연평균금액)으로 「중소 소프트웨어사업자의 사업 참여 지원에 관한 지침」에 따라 대기업 참여 제한"
    assert _firm_size(edunet, {"sme": False}, 4_370_000_000, 4_000_000_000)[0] == "미충족", "총액이 40억 넘어도 공고가 밝힌 구간으로 판단"
    lt06 = "40억원 이상 80억원 미만인 사업으로 매출액 8천억원 이상 대기업은 입찰에 참여할 수 없으며, 상호출자제한기업집단에 속하는 기업도 참여할 수 없습니다."
    assert _firm_size(lt06, {"sme": False, "mutual_investment_restricted": False, "revenue_krw": 572_026_600_945}, None, 4_000_000_000)[0] == "충족"
    assert _firm_size("「소프트웨어 진흥법」 제48조에 따른 지침 준수", {"sme": False}, None, 4_000_000_000)[0] == "참고"
    facts = {"qualifications": {"industries": [{"name": "소프트웨어사업자(컴퓨터관련서비스사업)", "code": "1468", "valid": True}]}}
    assert _industry(["정보통신공사업자(업종코드 : 0036)"], facts)[0] == "미충족", "코드가 있으면 분명한 미충족"
    assert _industry(["소프트웨어사업자 신고를 필한 업체"], facts)[0] == "충족"
    assert len(_split_bullets("아래 자격을 모두 갖춘 자 ㅇ 나라장터 등록 업체 ㅇ 부정당업자에 해당하지 않는 자")) == 3


def test_joint_venture_method_is_not_obligation() -> None:
    import re
    jv = next(r for r in RULES if r["id"] == "joint_venture")
    def mandatory(t):
        return any(re.search(p, t) for p in jv["required_patterns"]) and not any(re.search(p, t) for p in jv["conditional_patterns"])
    assert not mandatory("공동수급체를 구성하여 입찰에 참가하는 경우 공동이행방식으로만 입찰참여가 가능합니다")
    assert not mandatory("공동이행방식으로만 입찰참여가 가능하며 공동수급체 구성원은 각각 입찰참가자격을 갖추어야 합니다.")
    assert not mandatory("공동수급체의 경우 대표사는 반드시 구성원사의 입찰보증금 납부대상 여부를 확인")
    assert mandatory("본 사업은 공동수급체를 구성하여야 입찰에 참가할 수 있습니다.")
    assert mandatory("단독 입찰 불가, 공동수급만 허용")
