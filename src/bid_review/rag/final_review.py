"""T4 보고서 생성·검증 뒤의 조건부 라우팅(t4_route)과 최종 검토(final_review).

업무 결과 생성 → 예외 여부 판단 → 필요 시 Human Review → 최종 결과.

t4_route 분기 (plan_after_report)
- 검증 failed(또는 생성 실패)이고 재생성 0회     → regenerate  (t4_report로 돌아가 한 번 다시 만든다)
- 재생성 후에도 failed                            → final_review
- 판정 보류 / 차단성 검증 needs_review / T2·T3 평가 차단성 항목 → final_review
- 판정이 정해졌고(Go·조건부 Go·No-Go) 차단성 항목 없음 → end (참고 항목 advisories는 보고서·결재 화면에 표시)

차단성(blocking): 금액·마감일 원문 근거 없음, T1 금액 불일치, 참가자격 미충족 의심, 법인명 불일치, 공고 식별 충돌, 데이터 불일치(failed)
참고(advisory): 기술 요구사항 부분 충족, 담당자가 이미 승인한 T1.5 미확인 항목, 시장 데이터 부족, 회사 증빙 한계

final_review: checkpointer가 있으면 interrupt()로 멈추고 결재 응답을 받는다(웹 결재함의 본부장 결정이 이 지점을 재개한다).
checkpointer가 없으면 decision="final_review_required"로 끝낸다. AI는 최종 결정을 쓰지 않는다(사람 응답만 final_decision이 된다).
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Literal

FINAL_DECISIONS = ("Go", "조건부 Go", "No-Go", "보류")
FINAL_ACTIONS = ("approve", "reject", "override")
SETTLED = {"Go", "조건부 Go", "No-Go"}


def _evaluation_pending(state: dict[str, Any]) -> int:
    """T2·T3 평가의 차단성 확인 항목 수(참고 항목은 세지 않는다). blocking 표시가 없는 예전 기록은 차단성으로 본다."""
    evaluation = state.get("agent23_evaluation") or {}
    return sum(1 for check in evaluation.get("checks", [])
               if check.get("status") == "needs_review" and check.get("blocking", True))


def advisory_count(state: dict[str, Any]) -> int:
    return len((state.get("report_validation") or {}).get("advisories") or []) + \
        len((state.get("agent23_evaluation") or {}).get("advisories") or [])


def plan_after_report(state: dict[str, Any]) -> dict[str, Any]:
    """t4_route 분기와 사유. 순수 함수(테스트에서 그대로 쓴다)."""
    validation = (state.get("report_validation") or {}).get("status")
    generation_failed = state.get("t4_status") in {"failed", "blocked"} or not state.get("report")
    attempts = int(state.get("report_attempts") or 0)
    if validation == "failed" or generation_failed:
        if attempts < 1:
            return {"action": "regenerate", "reason": "보고서 검증 실패(또는 생성 실패) → 한 번 다시 생성"}
        return {"action": "final_review", "reason": "보고서를 다시 생성해도 검증 실패 → 담당자 최종 검토"}
    decision = (state.get("report") or {}).get("decision_status")
    reasons = []
    if decision not in SETTLED:
        reasons.append(f"판정 {decision or '없음'}(보류)")
    if validation == "needs_review":
        blocking = [c["check_id"] for c in (state.get("report_validation") or {}).get("checks", [])
                    if c.get("blocking", True) and c.get("status") == "needs_review"]
        reasons.append("보고서 검증 차단성 항목(" + ", ".join(blocking[:4]) + ")" if blocking else "보고서 검증 보완 필요")
    if pending := _evaluation_pending(state):
        reasons.append(f"T2·T3 근거 평가 차단성 항목 {pending}건")
    if reasons:
        return {"action": "final_review", "reason": " / ".join(reasons) + " → 담당자 최종 검토"}
    note = f", 참고 항목 {n}건은 보고서·결재 화면에 표시" if (n := advisory_count(state)) else ""
    return {"action": "end", "reason": f"판정 {decision}, 차단성 검증 항목 없음 → 종료{note}(결재는 웹에서 진행)"}


def validate_final_review_response(response: Any, state: dict[str, Any]) -> dict[str, Any]:
    """결재 응답 검증. hitl_review.validate_review_response와 같은 수준으로 엄격하게 본다."""
    if not isinstance(response, dict):
        raise ValueError("최종 검토 응답은 JSON 객체여야 합니다.")
    if set(response) - {"action", "reviewer", "note", "final_decision"}:
        raise ValueError("최종 검토 응답에 허용되지 않은 항목이 있습니다.")
    action = response.get("action")
    if action not in FINAL_ACTIONS:
        raise ValueError("action은 approve / reject / override 중 하나여야 합니다.")
    for key in ("reviewer", "note"):
        if not isinstance(response.get(key), str) or not response[key].strip():
            raise ValueError(f"{key}를 입력해야 합니다.")
    final = response.get("final_decision")
    recommended = (state.get("report") or {}).get("decision_status")
    if action == "override":
        if final not in FINAL_DECISIONS:
            raise ValueError(f"override에는 final_decision({' / '.join(FINAL_DECISIONS)})이 필요합니다.")
    elif final is not None:
        raise ValueError("final_decision은 override에서만 사용할 수 있습니다.")
    if action == "approve":
        if recommended not in FINAL_DECISIONS:
            raise ValueError("승인할 AI 권고가 없습니다. override로 결정을 직접 입력하거나 reject하세요.")
        final = recommended
    return {"action": action, "reviewer": response["reviewer"].strip(), "note": response["note"].strip(),
            "final_decision": final if action != "reject" else None}


def apply_final_review(state: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    history = deepcopy(state.get("final_review_history") or [])
    history.append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **answer,
                    "ai_recommendation": (state.get("report") or {}).get("decision_status"),
                    "report_validation": (state.get("report_validation") or {}).get("status")})
    if answer["action"] == "reject":
        return {"final_decision": None, "final_review_history": history, "decision": "final_review_rejected",
                "routing_reasons": [*state.get("routing_reasons", []), f"최종 검토 반려: {answer['note']}"]}
    return {"final_decision": answer["final_decision"], "final_review_history": history,
            "decision": "final_review_complete",
            "routing_reasons": [*state.get("routing_reasons", []),
                                f"최종 검토 {answer['action']}: {answer['final_decision']} — {answer['note']}"]}


def final_review_payload(state: dict[str, Any]) -> dict[str, Any]:
    report = state.get("report") or {}
    return {
        "kind": "final_review", "run_id": state.get("run_id"),
        "ai_recommendation": report.get("decision_status"), "decision_label": report.get("decision_label"),
        "report_validation": state.get("report_validation") or {},
        "reasons": (state.get("routing_plan_after_report") or {}).get("reason"),
        "allowed_actions": list(FINAL_ACTIONS), "final_decisions": list(FINAL_DECISIONS),
        "instructions": "approve는 AI 권고를 최종 결정으로 받아들임, override는 final_decision을 직접 정함, reject는 보고서 반려.",
    }


def make_final_review_node(checkpointer):
    def final_review(state: dict[str, Any]) -> dict[str, Any]:
        if checkpointer is None:
            return {"decision": "final_review_required",
                    "routing_reasons": [*state.get("routing_reasons", []),
                                        (state.get("routing_plan_after_report") or {}).get("reason", "최종 검토 필요")]}
        from langgraph.types import interrupt  # noqa: PLC0415
        # 재개하면 Node 처음부터 다시 실행된다. interrupt 앞에는 기록·외부 호출을 두지 않는다.
        response = interrupt(final_review_payload(state))
        return apply_final_review(state, validate_final_review_response(response, state))
    return final_review


def route_after_report(state: dict[str, Any]) -> Literal["regenerate", "final_review", "end"]:
    return (state.get("routing_plan_after_report") or {}).get("action", "end")
