"""정정공고가 있으면 멈추지 않고 최신 차수 레코드로 바꿔 진행한다."""
from unittest.mock import patch

from bid_review.rag import workflow


def record(order: str, budget: str) -> dict:
    return {"notice": {"bidNtceNo": "R26BK01", "bidNtceOrd": order, "asignBdgtAmt": budget, "bidClseDt": "2026-12-30 10:00"},
            "attachments": [], "attachment_lookup": {"status": "found", "attachments": []},
            "change_history": {"status": "changes_found", "changes": [
                {"bidNtceOrd": "001", "chgItemNm": "배정예산", "bfchgVal": "5000000000", "afchgVal": "5500000000"}]}}


def test_lookup_switches_to_latest_order() -> None:
    graph = workflow.create_bid_review_graph()
    node = graph.nodes["g2b_notice_lookup"].bound
    calls = []

    def fake_fetch(no, order="000", session=None):
        calls.append(order)
        return record(order, "5500000000" if order == "001" else "5000000000")

    state = {"notice_no": "R26BK01", "notice_order": "000",
             "case_identity": {"notice_no": "R26BK01", "notice_order": "000", "conflicts": []}}
    with patch.object(workflow, "fetch_notice_by_number", fake_fetch), \
         patch.object(workflow, "compare_notice_pdf_bytes", lambda *a, **k: {"status": "skipped"}):
        result = node.invoke(state)
    assert calls == ["000", "001"]
    lookup = result["g2b_notice_lookup"]
    assert lookup["notice"]["bidNtceOrd"] == "001" and lookup["notice"]["asignBdgtAmt"] == "5500000000"
    assert lookup["superseded_order"] == "000"
    identity = result["case_identity"]
    assert identity["notice_order"] == "001" and not identity["conflicts"], "최신 차수로 바꿨으니 차수 불일치가 아님"
