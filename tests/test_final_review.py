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
    ({"evaluation": {"checks": [{"check_id": "x", "status": "needs_review", "blocking": True}]}}, "차단성 항목 1건"),
])
def test_hold_or_needs_review_goes_to_final_review(kwargs, words) -> None:
    plan = plan_after_report(state(**kwargs))
    assert plan["action"] == "final_review" and words in plan["reason"]


def test_advisory_items_do_not_block_end() -> None:
    """참고 항목(기술 부분 충족, 담당자 승인한 T1.5 미확인, 시장 데이터 부족)만 있으면 종료하고 개수를 사유에 적는다."""
    s = state(decision="No-Go", evaluation={"checks": [{"check_id": "t2_match:DAR-001", "status": "needs_review", "blocking": False}],
                                            "advisories": [{"check_id": "t2_match:DAR-001"}]})
    s["report_validation"]["advisories"] = [{"check_id": "t15_gate"}, {"check_id": "market_evidence"}]
    plan = plan_after_report(s)
    assert plan["action"] == "end" and "참고 항목 3건" in plan["reason"]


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


@pytest.mark.skipif(importlib.util.find_spec("langgraph") is None, reason="LangGraph 필요")
def test_regeneration_repairs_failed_checks(tmp_path) -> None:
    """검증 실패를 일부러 만든 보고서 → 재생성 때 실패 항목으로 보정 → 실패 항목이 줄거나 통과."""
    import bid_review.rag.report_nodes as nodes
    import bid_review.rag.workflow as w
    from bid_review.models import CapabilityMatchingResult, RFPAnalysisResult
    real = nodes.ReportWriter

    class Corrupting(real):  # 매번 같은 오류를 내는 보고서 작성기(키 없는 환경의 결정적 실패를 흉내)
        def write(self, *args, **kwargs):
            report = super().write(*args, **kwargs)
            report = report.model_copy(update={"project_scale": report.project_scale.model_copy(update={"amount_krw": 123})})
            report.key_findings = [f for f in report.key_findings if f.topic != "핵심 리스크"]
            return report

    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"x")
    verification = w.CoreInfoVerification(document_id="fixture", status=w.VerificationStatus.CONFIRMED, categories={})
    with patch.object(w, "RFPExtractor") as extractor, patch.object(w, "T15Verifier") as verifier, \
         patch.object(w, "CapabilityMatcher") as matcher, patch.object(w.BidReviewCrew, "_load_profile"), \
         patch.object(w, "search_keyword", return_value=[]), patch.object(w, "search_semantic", return_value=[]), \
         patch.object(w, "project_profile", return_value="fixture"), patch.object(w, "search_similar_projects", return_value=[]), \
         patch.object(nodes, "ReportWriter", Corrupting):
        extractor.return_value.analyze.return_value = RFPAnalysisResult()
        verifier.return_value.verify.return_value = verification
        matcher.return_value.analyze.return_value = CapabilityMatchingResult(fit_score={"value": 0, "formula": "-"})
        result = w.create_bid_review_graph().invoke({"pdf_path": str(pdf), "company_path": None, "run_id": "repair"})
    history = [e for e in result["execution_history"] if e["node"] == "t4_validate"]
    assert len(history) == 2, "검증 실패 → 한 번 재생성"
    first_failed, second_failed = (set(h.get("failure_reasons") or []) for h in history)
    assert {"summary_budget", "report_sections"} <= first_failed
    assert not ({"summary_budget", "report_sections"} & second_failed), "보정한 항목은 두 번째 검증에서 통과"
    notes = result["report_regeneration_notes"]
    assert any("사업금액" in n for n in notes) and any("핵심 리스크" in n for n in notes)
    assert any(f["topic"] == "보고서 재생성 보정" for f in result["report"]["key_findings"])
    assert result["report_details"]["regeneration_notes"] == notes
