"""송하연 보완 검사(VAT 예외처리·공동도급 금지 우선·계약기간 불일치·OCR 보완): `python tests/test_vat_joint_ocr.py`."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bid_review import ocr, vat  # noqa: E402
from bid_review.agent01_rfp import JOINT_FORBID_RE, PageText, RFPExtractor, merge_document_results  # noqa: E402
from bid_review.models import RFPAnalysisResult, RFPFieldCandidate, RFPQualityGate  # noqa: E402
from bid_review.pdf_context import document_quality_context  # noqa: E402
from bid_review.rag import verification  # noqa: E402
from bid_review.settings import load_settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WATER_RFP = ROOT / "data/input/AI 영상 기반 상수도관 노후도 분석 및 GIS 연동 소프트웨어 개발 용역.pdf"
WATER_NOTICE = ROOT / "data/notice_attachments/R26BK01762350-000/notice.pdf"
CDW_RFP = ROOT / "data/input/AI의료 기술 개발 고도화 관련 임상연구정보검색시스템(CDW) 구축.pdf"
UNIV_RFP = ROOT / "data/input/통합정보시스템 고도화 구축 용역.pdf"
UNIV_NOTICE = ROOT / "data/notice_attachments/R26BK01747679-000/notice.pdf"
EXTRACTOR = RFPExtractor(load_settings())
# 시연 RFP에는 실제로 OCR이 필요한 쪽이 없다(표지·목차·빈 서식 오탐 정리 후). OCR 경로 검사는 모든 쪽을 비교하는 always 모드로 한다.
ALWAYS = RFPExtractor({**EXTRACTOR.settings, "rfp": {**EXTRACTOR.settings["rfp"], "ocr": {"mode": "always"}}})
_CACHE: dict = {}


def analyze(path: Path, kind: str = "rfp_pdf") -> RFPAnalysisResult:
    if (path, kind) not in _CACHE:
        _CACHE[(path, kind)] = EXTRACTOR.analyze(path, document_kind=kind)
    return _CACHE[(path, kind)].model_copy(deep=True)


def test_vat_basis_and_compare() -> None:
    assert vat.vat_basis("금 107,000,000원 (부가가치세 별도)") == "excluded"
    assert vat.vat_basis("기초금액 117,700,000원 부가가치세 포함") == "included"
    assert vat.vat_basis("추정가격 107,000,000원 부가가치세 제외") == "excluded"
    assert vat.vat_basis("1,070,500,000원 (VAT 포함, 5년간)") == "included"
    assert vat.vat_basis("300,000,000원") == "unknown"
    assert vat.vat_basis("부가세 미포함") == "excluded"
    assert vat.compare(107_000_000, "excluded", 117_700_000, "included")[0] == "same_after_vat"
    assert vat.compare(117_700_000, "included", 107_000_000, "excluded")[0] == "same_after_vat"
    assert vat.compare(107_000_000, "unknown", 117_700_000, "unknown")[0] == "vat_unknown"
    assert vat.compare(107_000_000, "excluded", 130_000_000, "included")[0] == "different"
    assert vat.compare(107_000_000, "excluded", 107_000_000, "included")[0] == "basis_mismatch"
    # 필수 사례(M33): VAT 기준을 모르면 숫자가 같아도 검증 완료로 보지 않는다.
    assert vat.compare(107_000_000, "unknown", 107_000_000, "included")[0] == "vat_unknown"
    assert vat.compare(107_000_000, "included", 107_000_000, "excluded")[0] == "basis_mismatch"
    assert vat.compare(107_000_000, "unknown", 107_000_000, "unknown")[0] == "same_basis_unknown"
    assert vat.compare(107_000_000, "excluded", 107_000_000, "excluded")[0] == "same"
    assert vat.convert(107_000_000, "unknown", "included") is None, "VAT 기준을 모르면 환산하지 않음"


def test_joint_venture_forbid_pattern() -> None:
    for text in ("공동도급은 허용하지 않음", "공동수급 허용 여부 : 불허", "공동수급(공동도급) 불가",
                 "본 사업은 공동계약을 허용하지 않습니다.", "공동수급(도급 및 하도급), 분합 납품은 허용하지 않음"):
        assert JOINT_FORBID_RE.search(text), text
    for text in ("공동수급을 허용하며, 하도급은 불허", "공동수급체 구성원은 다른 공동수급체에 중복 참여할 수 없다",
                 "공동수급자는 중복으로 참여할 수 없음", "공동수급 허용, 하도급 불허",
                 "공동수급협정서는 제출할 수 없음", "공동이행방식 공동수급 허용"):
        assert not JOINT_FORBID_RE.search(text), text
    assert RFPExtractor._joint_venture_summary("공동수급 허용 여부 : 불허\n공동이행방식 서식 첨부") == "공동도급(공동수급) 불허 — 단독 입찰만 가능"
    assert RFPExtractor._joint_venture_summary("공동이행방식에 의한 공동수급 허용, 대표사를 포함하여 3개사 이하").startswith("공동이행방식 허용")


def test_classify_joint_clause() -> None:
    """M33 필수 사례: 공동도급 자체 금지와 구성원·중복참여·하도급 제한을 구분한다."""
    from bid_review.agent01_rfp import classify_joint_clause as classify
    assert classify("공동도급 불허") == {"joint_forbidden"}
    assert classify("공동수급의 허용 여부: 허용하지 아니함") == {"joint_forbidden"}
    assert classify("공동수급자는 중복으로 참여할 수 없음") == {"duplicate_participation"}
    assert classify("공동수급 허용, 하도급 불허") == {"joint_allowed", "subcontract_forbidden"}
    assert "member_restriction" in classify("공동수급체 구성원은 대표사를 포함하여 3개사 이하로 한다")
    assert classify("공동수급(도급 및 하도급), 분합 납품은 허용하지 않음") == {"joint_forbidden"}
    assert classify("공동수급 불가능") == {"joint_forbidden"}
    assert RFPExtractor._joint_venture_summary("공동수급 허용, 하도급 불허") == "공동도급(공동수급) 허용; 하도급 불허"
    assert RFPExtractor._joint_venture_summary("공동수급자는 중복으로 참여할 수 없음") == "공동수급체 중복 참여 제한"


def test_merge_joint_conflict_keeps_both_sources() -> None:
    """RFP 허용(하도급 불허) ↔ 공고문 금지: '불허' 글자만으로 금지로 보지 않고, 충돌 근거를 양쪽 다 남긴다."""
    rfp, notice = analyze(WATER_RFP), analyze(WATER_NOTICE, "notice_pdf")
    rfp.basic_info.joint_venture_policy = RFPFieldCandidate(value="공동도급(공동수급) 허용; 하도급 불허", source_page=4,
                                                           source_excerpt="공동수급 허용, 하도급 불허")
    notice.basic_info.joint_venture_policy = RFPFieldCandidate(value="공동도급(공동수급) 불허 — 단독 입찰만 가능", source_page=1,
                                                              source_excerpt="공동도급 불허", source_document="notice_pdf")
    merged = merge_document_results(rfp, notice)
    conflict = next(c for c in merged.conflicts if c.field == "joint_venture_policy")
    assert conflict.rfp_value.source_excerpt == "공동수급 허용, 하도급 불허" and conflict.notice_value.source_excerpt == "공동도급 불허"


def test_basic_info_checks_joint_forbid_first() -> None:
    """금지 조항(4쪽)이 공동수급 서식 안내(28쪽)보다 우선한다. 이전에는 '공동이행방식 허용'으로 오판."""
    policy = analyze(WATER_RFP).basic_info.joint_venture_policy
    assert policy.value.startswith("공동도급(공동수급) 불허") and policy.source_page == 4
    assert "허용하지 않" in policy.source_excerpt
    pages = [PageText(1, "표지"), PageText(2, "공동수급협정서 서식: 공동이행방식\n공동도급은 허용하지 않음")]
    basic, _, _ = EXTRACTOR._basic_info(pages, "rfp_pdf")
    assert "불허" in basic.joint_venture_policy.value and "공동이행방식 허용" not in basic.joint_venture_policy.value


def test_choose_reconciles_vat_only_difference() -> None:
    def cand(value: int, excerpt: str) -> RFPFieldCandidate:
        return RFPFieldCandidate(value=value, source_page=1, source_excerpt=excerpt, score=90, page_type="body_page")
    chosen, reason = EXTRACTOR._choose("budget_krw", [cand(117_700_000, "기초금액 117,700,000원 부가가치세 포함"),
                                                       cand(107_000_000, "사업예산: 107,000,000원 부가가치세 별도")])
    assert chosen.value == 107_000_000 and "VAT 표기 차이" in reason
    chosen, reason = EXTRACTOR._choose("budget_krw", [cand(117_700_000, "사업비: 117,700,000원"),
                                                       cand(107_000_000, "사업예산: 107,000,000원")])
    assert chosen.value is None and "VAT 조건 원문 확인" in reason, "VAT 기준을 모르면 자동 확정하지 않음"


def test_merge_vat_difference_is_not_conflict() -> None:
    """RFP 107,000,000원(VAT 별도) ↔ 공고문 117,700,000원(VAT 포함)은 충돌이 아니다."""
    rfp, notice = analyze(WATER_RFP), analyze(WATER_NOTICE, "notice_pdf")
    assert notice.basic_info.budget_krw.value == 117_700_000
    merged = merge_document_results(rfp, notice)
    assert not [c for c in merged.conflicts if c.field in {"budget_krw", "estimated_price_krw"}]
    notes = [r.reason for r in merged.basic_info_selection_reasons if r.field == "budget_krw_vat"]
    assert notes and "VAT 표기 차이" in notes[0]
    # 같은 쌍에서 공고문 금액이 VAT 기준을 맞춰도 다르면 실제 충돌로 남긴다.
    notice.basic_info.budget_krw.value = 130_000_000
    notice.basic_info.budget_krw.source_excerpt = "기초금액 130,000,000원 부가가치세 포함"
    merged = merge_document_results(rfp, notice)
    assert [c for c in merged.conflicts if c.field == "budget_krw"]


def test_merge_contract_period_conflict() -> None:
    """통합정보시스템: RFP 2027년 2월 15일 ↔ 공고문 2026년 2월 15일."""
    merged = merge_document_results(analyze(UNIV_RFP), analyze(UNIV_NOTICE, "notice_pdf"))
    conflict = next(c for c in merged.conflicts if c.field == "contract_period")
    assert "2027년 2월 15일" in conflict.reason and "2026년 2월 15일" in conflict.reason
    assert not merged.quality_gate.passed


def test_merge_keeps_forbid_over_allow() -> None:
    rfp, notice = analyze(WATER_RFP), analyze(WATER_NOTICE, "notice_pdf")
    notice.quality_gate = RFPQualityGate(status="passed")
    notice.basic_info.joint_venture_policy = RFPFieldCandidate(value="공동이행방식 허용", source_page=1,
                                                              source_excerpt="공동이행방식 허용", source_document="notice_pdf")
    notice.eligibility_requirements = []
    merged = merge_document_results(rfp, notice)
    assert "불허" in merged.basic_info.joint_venture_policy.value
    assert any(c.field == "joint_venture_policy" for c in merged.conflicts)
    assert any(e.evidence.section == "공동도급 참가 제한" for e in merged.eligibility_requirements)


def test_t15_api_crosscheck_vat_exception() -> None:
    rfp = analyze(WATER_RFP)
    original = verification.search_keyword
    verification.search_keyword = lambda *args, **kwargs: []
    try:
        verifier = verification.T15Verifier.__new__(verification.T15Verifier)

        def budget_claim(amount: str):
            result = verifier._verify_amounts(rfp, "doc", "R26BK01762350", {"bidNtceNo": "R26BK01762350", "asignBdgtAmt": amount}, "found", None)
            return next(c for c in result.claims if c.field == "g2b_crosscheck_budget_krw")
        assert budget_claim("117700000").status == verification.VerificationStatus.CONFIRMED
        assert budget_claim("130000000").status == verification.VerificationStatus.CONFLICT
        # VAT 기준이 모호하면 멈추지 않고 '세금 포함 유무 확인 필요'를 조건부 Go 조건으로 넘긴다.
        unclear = budget_claim("107000000")
        assert unclear.status == verification.VerificationStatus.CONFIRMED
        assert any(c.check_id == verification.VAT_CHECK_ID for c in unclear.checks)
    finally:
        verification.search_keyword = original


def test_t15_collapses_duplicate_amount_and_schedule_candidates() -> None:
    """같은 표 셀을 여러 방식으로 읽어도 핵심정보 검증 화면에는 같은 사실을 한 번만 보인다."""
    rfp = RFPAnalysisResult()
    amount = RFPFieldCandidate(value=6_371_823_000, source_page=4,
                               source_excerpt="사업예산: 6,371,823,000원 (부가가치세 포함, 총액)",
                               source_document="notice_pdf", score=110, page_type="table_heavy_page")
    period = RFPFieldCandidate(value="2027.1.1. ~ 2027.12.31.", source_page=4,
                               source_excerpt="사업기간: 2027.1.1. ~ 2027.12.31.",
                               source_document="notice_pdf", score=110, page_type="table_heavy_page")
    rfp.basic_info_candidates.budget_krw = [amount.model_copy(deep=True) for _ in range(5)]
    rfp.basic_info_candidates.contract_period = [period.model_copy(deep=True) for _ in range(5)]
    verifier = verification.T15Verifier.__new__(verification.T15Verifier)
    amounts = verifier._verify_amounts(rfp, "doc", None, None, "not_attempted", None)
    schedules = verifier._verify_schedule(rfp, "doc", None, None, "not_attempted", None)
    assert len([claim for claim in amounts.claims if claim.field == "budget_krw"]) == 1
    assert len([claim for claim in schedules.claims if claim.field == "contract_period"]) == 1


def test_ocr_fallback_replaces_broken_page() -> None:
    """OCR 엔진이 있으면 OCR 텍스트가 더 나은 쪽을 OCR 텍스트로 대체한다."""
    original = (ocr.engine_available, ocr.ocr_page)
    ocr.engine_available = lambda: True
    ocr.ocr_page = lambda page, lang="kor+eng", resolution=300, psm=4: ("사업명 : 통합정보시스템 고도화 구축 용역\n발주기관 : 테스트대학교 정보화본부\n"
                                                               "사업 개요와 추진 배경, 주요 과업 범위를 OCR로 읽은 본문 텍스트입니다" * 3)
    try:
        pages, _, analyses, _ = ALWAYS._extract_pages(UNIV_RFP)
        applied = [a.page_number for a in analyses if a.ocr_applied]
        assert applied and all("tesseract_ocr" in a.extraction_methods for a in analyses if a.ocr_applied)
        assert all(p.page_type != "body_page" or not p.ocr_applied or "통합정보시스템" in p.text for p in pages)
        off = RFPExtractor({**EXTRACTOR.settings, "rfp": {**EXTRACTOR.settings["rfp"], "ocr": {"mode": "off"}}})
        assert not any(a.ocr_applied for a in off._extract_pages(UNIV_RFP)[2])
    finally:
        ocr.engine_available, ocr.ocr_page = original
    assert not any(a.ocr_applied for a in analyze(UNIV_RFP).page_analysis), "엔진이 없으면 기존 추출 그대로"
    assert document_quality_context(analyze(UNIV_RFP))["ocr_applied_pages"] == []


def test_ocr_text_reaches_extraction_and_agent_context() -> None:
    """OCR로 읽은 사업금액·VAT·기간이 T1 기본정보 후보와 LLM 전달 문맥(document_context)까지 전달되는지."""
    original = (ocr.engine_available, ocr.ocr_page)
    ocr.engine_available = lambda: True
    # 실제 OCR처럼 기존 글자를 보존하면서(금액·날짜 누락 없이) 표 이미지 속 내용을 더 읽어 낸 경우를 흉내 낸다.
    ocr.ocr_page = lambda page, lang="kor+eng", resolution=300, psm=4: (page.extract_text() or "") + "\n" + (
        "가. 사업금액 : 금 123,000,000원 (부가가치세 포함)\n"
        "나. 사업기간 : 계약일로부터 2027년 3월 31일까지\n"
        "다. 입찰참가자격 : 소프트웨어사업자로 등록한 업체로서 중소기업확인서를 소지한 자")
    try:
        result = RFPExtractor(ALWAYS.settings).analyze(UNIV_RFP)
    finally:
        ocr.engine_available, ocr.ocr_page = original
    applied = {a.page_number for a in result.page_analysis if a.ocr_applied}
    assert applied
    budget = [c for c in result.basic_info_candidates.budget_krw if c.value == 123_000_000]
    assert budget and budget[0].source_page in applied and "부가가치세 포함" in budget[0].source_excerpt
    assert any("2027년 3월 31일" in str(c.value) and c.source_page in applied for c in result.basic_info_candidates.contract_period)
    context = document_quality_context(result)
    assert set(context["ocr_applied_pages"]) == applied and "OCR" in context["document_quality_summary"]


def test_ocr_choose_checks_quality_not_length() -> None:
    """M33: 길이가 아니라 깨짐·문장 구조·금액/날짜 보존으로 OCR 채택을 판단한다."""
    good = "가. 사업금액 : 금 107,000,000원 (부가가치세 별도)\n다. 과업기간 : 계약일로부터 2027년 12월 30일 까지"
    assert ocr.choose("···· ---- ||||", "제안요청서 사업 개요 및 추진 배경에 대한 설명입니다 사업 범위와 목적")[0]
    # 더 길어도 기존 금액·날짜가 빠지면 채택하지 않는다.
    adopted, why = ocr.choose(good, good.replace("107,000,000", "1O7,OOO,OOO") + " 추가 설명 문장이 길게 이어집니다" * 5)
    assert not adopted and "금액" in why
    # 글자는 많아도 깨진 OCR은 채택하지 않는다.
    adopted, why = ocr.choose("짧음", "가 나 다 라 마 바 사 아 자 차 카 타 파 하 ※ ※ ◆ ◆ ■ ■ ▲ ▲ ● ● ○ ○ ◎ ◎ ")
    assert not adopted
    # 기존과 거의 같은 OCR(점수 개선 10% 미만)은 기존 유지
    assert not ocr.choose(good, good)[0]
    assert not ocr.choose("abc", None)[0] and not ocr.is_better("abc", None)


def test_ocr_attempt_limit_counts_attempts_and_logs_decisions() -> None:
    """max_pages는 채택 수가 아니라 실제 OCR 시도 수를 제한하고, 시도·성공·사유를 페이지별로 남긴다."""
    original = (ocr.engine_available, ocr.ocr_page)
    calls: list[int] = []
    ocr.engine_available = lambda: True

    def fake(page, lang="kor+eng", resolution=300, psm=4):
        calls.append(1)
        return "※ ◆ ■"  # 매번 미채택될 깨진 결과
    ocr.ocr_page = fake
    try:
        limited = RFPExtractor({**EXTRACTOR.settings, "rfp": {**EXTRACTOR.settings["rfp"], "ocr": {"mode": "always", "max_pages": 2}}})
        analyses = limited._extract_pages(UNIV_RFP)[2]
        attempted = [a for a in analyses if a.ocr_attempted]
        assert len(calls) == 2 and len(attempted) == 2, "채택이 0건이어도 시도 2번에서 멈춘다"
        assert all(a.ocr_succeeded and a.ocr_decision.startswith("미채택") and not a.ocr_applied for a in attempted)
        skipped = [a for a in analyses if not a.ocr_attempted]
        assert skipped and all("상한" in (a.ocr_decision or "") for a in skipped)
    finally:
        ocr.engine_available, ocr.ocr_page = original
    no_engine = analyze(UNIV_RFP).page_analysis
    assert all(not a.ocr_attempted for a in no_engine)
    assert all("엔진 없음" in a.ocr_decision for a in no_engine if a.ocr_required)


def test_structural_pages_are_not_ocr_false_positives() -> None:
    """표지 그림자 글자·목차 점선·빈 제출 서식의 반복은 정상이다. 기존 시연 RFP 3건에서 OCR 필요 쪽이 없어야 한다."""
    for path in (WATER_RFP, CDW_RFP, UNIV_RFP):
        flagged = [a.page_number for a in analyze(path).page_analysis if a.ocr_required]
        assert flagged == [], (path.name, flagged)
    assert EXTRACTOR._ocr_reason("통통통통합합합합정정정정보보보보", "body_page", []) is not None  # 본문이면 여전히 깨짐으로 본다


def test_merged_table_cells_keep_parent_labels() -> None:
    """세로 병합 셀은 행마다 상위 구분을 채우고, 가로 병합 칸은 위 값으로 잘못 채우지 않는다(상수도관 26쪽 평가표)."""
    page = next(p for p in EXTRACTOR._extract_pages(WATER_RFP)[0] if p.number == 26)
    credit = next(r for r in page.table_rows if "신용평가 등급" in r)
    assert credit.startswith("기술 능력 평가 (90점) | 정량 평가 (20점) | 경영상태") and credit.endswith("| 2 | 사업부서 평가")
    price = next(r for r in page.table_rows if "입찰가격 평점산식" in r)
    assert price.startswith("가격평가 (10점) |  | 입찰가격") and "정성" not in price


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("vat/joint/ocr OK")
