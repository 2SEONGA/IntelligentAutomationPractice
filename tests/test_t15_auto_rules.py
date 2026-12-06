"""T1.5 자동 확정 규칙: 공고문 일정=나라장터 마감일이면 자동 확정, 정정공고만으로는 멈추지 않음."""
from bid_review.rag.verification import T15Verifier, VerificationCheck, VerificationStatus as S, VerifiedClaim


def notice_claim() -> VerifiedClaim:
    return VerifiedClaim(category="schedule", field="proposal_deadline", status=S.HUMAN_REVIEW, checks=[VerificationCheck(
        check_id="notice_pdf_extraction", label="공고문 PDF 일정 추출", status=S.HUMAN_REVIEW, detail="-")])


def test_notice_date_matching_api_is_confirmed() -> None:
    claim = notice_claim()
    T15Verifier._settle_notice_date(claim, ["2026-12-30T10:00"], {"bidClseDt": "2026-12-30 10:00"})
    assert claim.checks[0].status == S.CONFIRMED and "자동 확정" in claim.checks[0].detail


def test_notice_date_differing_from_api_needs_review() -> None:
    claim = notice_claim()
    T15Verifier._settle_notice_date(claim, ["2026-12-28"], {"bidClseDt": "2026-12-30 10:00"})
    assert claim.checks[0].status == S.HUMAN_REVIEW and claim.unresolved_questions


def test_no_api_date_keeps_review() -> None:
    claim = notice_claim()
    T15Verifier._settle_notice_date(claim, ["2026-12-30"], None)
    assert claim.checks[0].status == S.HUMAN_REVIEW
