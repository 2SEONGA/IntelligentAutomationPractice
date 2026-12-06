"""CrewAI 실행도 나라장터 공고 조회·유사 사업 결과를 남기고, 체크리스트가 그것을 쓴다."""
import json
from unittest.mock import patch

from bid_review import g2b_context
from bid_review.models import RFPAnalysisResult


def test_context_is_written_and_failures_do_not_raise(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(g2b_context.ENV, "1")
    lookup = {"notice": {"bidNtceNo": "R26BK01", "bidNtceNm": "통합정보시스템 고도화", "dminsttNm": "어느기관",
                         "asignBdgtAmt": "8156000000"}}
    with patch("bid_review.web.notices.fetch_notice_by_number", return_value=lookup), \
         patch.object(g2b_context, "_similar", return_value=([{"title": "유사", "award": {"prtcptCnum": "3"}}], "found 1")):
        path = g2b_context.write_context(tmp_path, tmp_path / "rfp.pdf", RFPAnalysisResult(), {"bidNtceNo": "R26BK01"})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["g2b_notice_lookup"]["status"] == "found" and data["similar_projects"][0]["title"] == "유사"

    no_number = g2b_context.build_context(tmp_path / "rfp.pdf", RFPAnalysisResult())
    assert no_number["g2b_notice_lookup"]["status"] == "not_requested"
    assert no_number["similar_projects_status"].startswith(("unavailable", "none", "found"))


def test_checklist_uses_context_when_no_langgraph_result() -> None:
    from bid_review.checklist import evaluate
    from bid_review.settings import load_config
    context = {"g2b_notice_lookup": {"notice": {"bidNtceNm": "통합정보시스템 고도화", "dminsttNm": "어느기관",
                                                "asignBdgtAmt": "8156000000"}},
               "similar_projects": [{"title": "유사", "rerank_label": "관련", "award": {"prtcptCnum": "2"}}]}
    items = {i["id"]: i for i in evaluate({"project_scale": {}}, {}, None, load_config("checklist"), [], context)}
    assert items["S1"]["ai"] == 1 and items["S5"]["ai"] == 1 and items["S5"]["evidence"].startswith("[직전 차수 없음")
