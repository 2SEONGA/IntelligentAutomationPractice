"""담당자 개인정보(이름·전화·이메일)는 읽는 즉시 지운다. 기관명·금액·일정·번호류는 남긴다."""
from bid_review.agent01_rfp import PageText
from bid_review.privacy import REMOVED, drop_contact_lines, scrub_text, strip_contact_fields
from bid_review.rag.corpus import _privacy_filter


def test_scrub_removes_contacts_but_keeps_business_values() -> None:
    assert scrub_text("담당자 : 남덕현 (gthb@gthbsf.org)") == f"담당자 : {REMOVED} ({REMOVED})"
    assert REMOVED in scrub_text("문의: 홍길동 주무관 02-123-4567") and "02-123-4567" not in scrub_text("문의: 홍길동 02-123-4567")
    for keep in ("계약담당자: 조달청 정보기술용역과", "사업금액 107,000,000원 (부가가치세 별도)", "기간 2026. 03. 01 ~ 2027. 02. 28",
                 "사업자등록번호 202-81-32975", "제안서 제출: 2026-12-30 14:00", "업종코드 1468", "공고번호 R26BK01762350-000"):
        assert scrub_text(keep) == keep, keep
    for phone in ("(02) 3497-6900", "010-1234-5678", "01012345678", "1588-1234"):
        assert scrub_text(phone) == REMOVED, phone


def test_pdf_page_text_is_scrubbed_at_extraction() -> None:
    page = PageText(1, "제출처 담당자: 김철수 kim@agency.go.kr", table_rows=["연락처 | 031-123-4567"])
    assert "김철수" not in page.text and "kim@" not in page.text and "031-123-4567" not in page.table_rows[0]


def test_index_drops_contact_rows() -> None:
    text = "사업명: 통합 유지관리\n담당자: 이영희\n연락처\n02-555-1234\n사업기간: 12개월"
    kept, removed = drop_contact_lines(text)
    assert kept == "사업명: 통합 유지관리\n사업기간: 12개월" and removed == 3
    assert _privacy_filter(text) == (kept, removed), "색인 생성(corpus)도 같은 규칙"


def test_g2b_records_lose_officer_fields() -> None:
    record = {"bidNtceNo": "R26BK0001", "ntceInsttNm": "조달청", "ntceInsttOfclNm": "홍길동",
              "ntceInsttOfclTelNo": "02-123-4567", "ntceInsttOfclEmailAdrs": "a@b.kr", "dminsttNm": "수자원공사",
              "nested": [{"exctvNm": "김대표", "rgnNm": "과천시"}], "basic": {"ceoNm": "신장호", "telNo": "02-1", "corpNm": "회사"}}
    clean = strip_contact_fields(record)
    assert clean == {"bidNtceNo": "R26BK0001", "ntceInsttNm": "조달청", "dminsttNm": "수자원공사",
                     "nested": [{"rgnNm": "과천시"}], "basic": {"corpNm": "회사"}}
    assert "ntceInsttOfclNm" in record, "원본 객체는 바꾸지 않음"
