"""T4 이후 조건부 라우팅(t4_route)과 최종 검토(final_review): 4가지 분기와 응답 검증."""
from __future__ import annotations

import importlib.util
from unittest.mock import patch

import pytest

from bid_review.rag.final_review import plan_after_report, validate_final_review_response


def state(decision="Go", validation="passed", attempts=0, evaluation=None, report=True):
    return {"report": {"decision_status": decision} if report else None, "t4_status": "generated",
            "report_validation": {"status": validation}, "report_attempts": attempts,
            "agent23_evaluation": evaluation or {"checks": []}}


def test_failed_validation_regenerates_once() -> None:
    assert plan_after_report(state(validation="failed"))["action"] == "regenerate"
    assert plan_after_report(state(report=False, validation="not_run"))["action"] == "regenerate", "생성 실패도 한 번 재생성"


def test_failed_again_goes_to_final_review() -> None:
    plan = plan_after_report(state(validation="failed", attempts=1))
    assert plan["action"] == "final_review" and "다시 생성해도" in plan["reason"]


@pytest.mark.parametrize("kwargs, words", [
    ({"decision": "보류"}, "보류"),
    ({"validation": "needs_review"}, "보완 필요"),
    ({"evaluation": {"checks": [{"check_id": "x", "status": "needs_review"}]}}, "확인 항목 1건"),
])
def test_hold_or_needs_review_goes_to_final_review(kwargs, words) -> None:
    plan = plan_after_report(state(**kwargs))
    assert plan["action"] == "final_review" and words in plan["reason"]


@pytest.mark.parametrize("decision", ["Go", "No-Go", "조건부 Go"])
def test_settled_and_passed_ends(decision) -> None:
    assert plan_after_report(state(decision=decision))["action"] == "end"


def test_final_review_response_is_strict() -> None:
    s = state(decision="조건부 Go")
    ok = validate_final_review_response({"action": "approve", "reviewer": "본부장", "note": "권고대로"}, s)
    assert ok["final_decision"] == "조건부 Go", "approve는 AI 권고를 최종 결정으로"
    over = validate_final_review_response({"action": "override", "reviewer": "본부장", "note": "전략 참여", "final_decision": "Go"}, s)
    assert over["final_decision"] == "Go"
    assert validate_final_review_response({"action": "reject", "reviewer": "본부장", "note": "보완"}, s)["final_decision"] is None
    bad = [
        "approve",                                                              # 객체 아님
        {"action": "approve", "reviewer": "본부장", "note": "x", "extra": 1},     # 허용되지 않은 항목
        {"action": "decide", "reviewer": "본부장", "note": "x"},                 # 없는 action
        {"action": "approve", "reviewer": " ", "note": "x"},                     # 검토자 없음
        {"action": "approve", "reviewer": "본부장", "note": ""},                 # 사유 없음
        {"action": "override", "reviewer": "본부장", "note": "x"},               # override인데 결정 없음
        {"action": "override", "reviewer": "본부장", "note": "x", "final_decision": "참여"},  # 없는 결정
        {"action": "approve", "reviewer": "본부장", "note": "x", "final_decision": "Go"},     # approve에 결정 지정
    ]
    for response in bad:
        with pytest.raises(ValueError):
            validate_final_review_response(response, s)


@pytest.mark.skipif(importlib.util.find_spec("langgraph") is None, reason="LangGraph 필요")
def test_graph_regenerates_then_final_review_without_checkpointer(tmp_path) -> None:
    """실제 그래프: 검증이 계속 failed면 t4_report를 한 번 더 실행하고 final_review로 간다."""
    import bid_review.rag.workflow as w
    from bid_review.models import CapabilityMatchingResult, RFPAnalysisResult
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"x")
    verification = w.CoreInfoVerification(document_id="fixture", status=w.VerificationStatus.CONFIRMED, categories={})
    failed = {"report_validation": {"status": "failed", "checks": [{"check_id": "schema", "status": "failed", "detail": "고정"}]},
              "t4_status": "generated_validation_failed"}
    with patch.object(w, "RFPExtractor") as extractor, patch.object(w, "T15Verifier") as verifier, \
         patch.object(w, "CapabilityMatcher") as matcher, patch.object(w.BidReviewCrew, "_load_profile"), \
         patch.object(w, "search_keyword", return_value=[]), patch.object(w, "search_semantic", return_value=[]), \
         patch.object(w, "project_profile", return_value="fixture"), patch.object(w, "search_similar_projects", return_value=[]), \
         patch.object(w, "validate_t4_report", return_value=failed):
        extractor.return_value.analyze.return_value = RFPAnalysisResult()
        verifier.return_value.verify.return_value = verification
        matcher.return_value.analyze.return_value = CapabilityMatchingResult(fit_score={"value": 0, "formula": "-"})
        result = w.create_bid_review_graph().invoke({"pdf_path": str(pdf), "company_path": None, "run_id": "t4-route"})
    nodes = [e["node"] for e in result["execution_history"]]
    assert nodes[-7:] == ["t4_report", "t4_validate", "t4_route", "t4_report", "t4_validate", "t4_route", "final_review"]
    assert result["report_attempts"] == 1 and result["decision"] == "final_review_required"
    assert any("한 번 다시 생성" in r for r in result["routing_reasons"])


def test_readme_graph_matches_code() -> None:
    """README·docs의 LangGraph 그림이 실제 코드의 Node·Edge와 같다(scripts/draw_langgraph.py)."""
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, str(root / "scripts/draw_langgraph.py"), "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
