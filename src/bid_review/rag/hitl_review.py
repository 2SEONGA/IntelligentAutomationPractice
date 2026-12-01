"""담당자 검토 응답 검증·수정 반영. interrupt 앞에는 기록·외부 호출을 하지 않는다."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from langgraph.types import interrupt

from ..models import Evidence, RFPAnalysisResult, RFPFieldCandidate
from . import review_memory

EDITABLE = {
    "budget_krw", "estimated_price_krw", "contract_period", "proposal_deadline",
    "bid_deadline", "proposal_submission_start", "joint_venture_deadline", "joint_venture_policy",
}

# 사업금액 자체의 값·VAT·총액 범위·공고 금액 대조가 미확정인 경우만 직접 입력을 요구한다.
# 다른 항목(참가자격·일정 등) 때문에 열린 담당자 검토에는 기존 승인 흐름을 유지한다.
BUDGET_CLAIM_FIELDS = {"budget_krw", "g2b_crosscheck_budget_krw"}


def budget_confirmation_required(verification: Any) -> bool:
    """T1.5가 사업금액 원문 확인을 요구하는지 판별한다."""
    if not isinstance(verification, dict):
        return False
    amount = (verification.get("categories") or {}).get("amount") or {}
    claims = amount.get("claims") or []
    return any(
        isinstance(claim, dict)
        and claim.get("field") in BUDGET_CLAIM_FIELDS
        and claim.get("status") != "confirmed"
        for claim in claims
    )


def validate_review_response(response: Any, state: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(response, dict):
        raise ValueError("검토 응답은 JSON 객체여야 합니다.")
    if set(response) - {"action", "reviewer", "note", "corrections", "confirmed_budget_krw"}:
        raise ValueError("검토 응답에 허용되지 않은 항목이 있습니다.")
    action = response.get("action")
    if action not in {"approve", "edit", "reject"}:
        raise ValueError("action은 approve / edit / reject 중 하나여야 합니다.")
    if action == "approve" and (state.get("case_identity") or {}).get("conflicts"):
        raise ValueError("공고 식별 정보가 불일치합니다. 원문과 공고번호를 확인하고 새 실행을 시작하세요.")
    for key in ("reviewer", "note"):
        if not isinstance(response.get(key), str) or not response[key].strip():
            raise ValueError(f"{key}를 입력해야 합니다.")
    changes = response.get("corrections", {})
    if not isinstance(changes, dict) or (action != "edit" and changes):
        raise ValueError("corrections는 edit에서만 사용할 수 있는 객체입니다.")
    if action == "edit" and not changes:
        raise ValueError("edit에는 최소 한 개의 수정 항목이 필요합니다.")
    confirmed_budget = response.get("confirmed_budget_krw")
    needs_budget = budget_confirmation_required(state.get("verification"))
    if action == "approve" and needs_budget:
        if (isinstance(confirmed_budget, bool) or not isinstance(confirmed_budget, int)
                or confirmed_budget <= 0):
            raise ValueError("사업금액 원문 확인이 필요합니다. 확인한 사업금액(원)을 입력하세요.")
    elif confirmed_budget is not None:
        raise ValueError("사업금액 직접 입력은 사업금액 원문 확인이 필요한 경우에만 사용할 수 있습니다.")
    if set(changes) - EDITABLE:
        raise ValueError("공고번호·문서 경로 등 실행 식별 정보는 수정할 수 없습니다.")
    clean = {}
    for field, raw in changes.items():
        if not isinstance(raw, dict) or set(raw) != {"value", "source_page", "source_excerpt", "source_document"}:
            raise ValueError(f"{field}: value·source_page·source_excerpt·source_document 네 항목이 필요합니다.")
        value = raw["value"]
        if field in {"budget_krw", "estimated_price_krw"}:
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                raise ValueError("금액은 0 이상의 정수 또는 null이어야 합니다.")
        elif value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{field}: 문자열 또는 null이어야 합니다.")
        if (isinstance(raw["source_page"], bool) or not isinstance(raw["source_page"], int)
                or raw["source_page"] < 1 or not isinstance(raw["source_excerpt"], str)
                or not raw["source_excerpt"].strip()):
            raise ValueError(f"{field}: 실제 원문 페이지와 발췌가 필요합니다.")
        candidate = RFPFieldCandidate.model_validate(raw)
        source_key = "notice_pdf_path" if candidate.source_document == "notice_pdf" else "pdf_path"
        if not state.get(source_key):
            raise ValueError(f"{field}: 해당 근거 문서가 이번 실행 입력에 없습니다.")
        clean[field] = candidate.model_dump(mode="json")
    return {"action": action, "reviewer": response["reviewer"].strip(),
            "note": response["note"].strip(), "corrections": clean,
            "confirmed_budget_krw": confirmed_budget}


def pause_for_human_review(state: dict[str, Any]) -> dict[str, Any]:
    # 재개하면 이 Node의 처음부터 실행된다. audit 기록·메모리 저장은 interrupt 뒤에서 한 번만 한다.
    store = review_memory.current_store()
    response = interrupt({
        "past_reviews": review_memory.recall(store, (review_memory.scope_of(state) or (None,))[0], exclude_run=state.get("run_id")),
        "kind": "bid_review", "run_id": state.get("run_id"),
        "notice_no": state.get("notice_no"), "notice_order": state.get("notice_order"),
        "verification": state.get("verification", {}),
        "basic_info": (state.get("rfp") or {}).get("basic_info", {}),
        "instructions": "승인은 후속 분석 진행 승인입니다. 자격 충족·최종 Go 결정이 아닙니다.",
        "allowed_actions": ["approve", "edit", "reject"], "editable_fields": sorted(EDITABLE),
        "budget_confirmation_required": budget_confirmation_required(state.get("verification")),
    })
    answer = validate_review_response(response, state)
    history = deepcopy(state.get("review_history") or [])
    audit = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "action": answer["action"], "reviewer": answer["reviewer"], "note": answer["note"],
             "verification_status": (state.get("verification") or {}).get("status"), "changes": {}}
    update: dict[str, Any] = {"reviewer": answer["reviewer"], "review_note": answer["note"]}
    if answer["action"] == "approve":
        confirmed_budget = answer.get("confirmed_budget_krw")
        if confirmed_budget is not None:
            rfp = deepcopy(state["rfp"])
            previous = deepcopy(rfp["basic_info"]["budget_krw"])
            candidate = {
                "value": confirmed_budget,
                # 직접 입력값은 원문 발췌를 가장하지 않는다. 기존 화면·보고서에서 출처를 명확히 구분한다.
                "source_page": None,
                "source_excerpt": f"담당자 직접 입력: {confirmed_budget:,}원",
                "confidence": "high",
                "score": 1.0,
                "source_document": previous.get("source_document") or "rfp_pdf",
                "page_type": None,
                "invalid_reason": None,
            }
            audit["changes"]["budget_krw"] = {"before": previous, "after": deepcopy(candidate)}
            rfp["basic_info"]["budget_krw"] = candidate
            candidates = rfp.setdefault("basic_info_candidates", {}).setdefault("budget_krw", [])
            for old in candidates:
                old["invalid_reason"] = "담당자 직접 입력으로 미선택; 변경 이력 참조"
            candidates.append(candidate)
            rfp["project_summary"]["budget_krw"] = confirmed_budget
            rfp["project_summary"]["budget_original_text"] = candidate["source_excerpt"]
            rfp = RFPAnalysisResult.model_validate(rfp).model_dump(mode="json")
            update.update(
                rfp=rfp,
                human_budget_override={"value": confirmed_budget, "label": "담당자 직접 입력"},
            )
        update.update(review_decision="approved", decision="human_approved_for_continuation")
    elif answer["action"] == "reject":
        update.update(review_decision="rejected", decision="human_rejected",
                      routing_reasons=[answer["note"]])
    else:
        rfp = deepcopy(state["rfp"])
        summary_fields = {"budget_krw": "budget_krw", "estimated_price_krw": "estimated_price_krw",
                          "contract_period": "period"}
        for field, candidate in answer["corrections"].items():
            audit["changes"][field] = {"before": deepcopy(rfp["basic_info"][field]), "after": candidate}
            rfp["basic_info"][field] = candidate
            # 기존 후보는 삭제하지 않고 미선택 사유를 남긴다. 선택된 값은 다음 T1.5에서 재검증한다.
            candidates = rfp.setdefault("basic_info_candidates", {}).setdefault(field, [])
            for old in candidates:
                old["invalid_reason"] = "담당자 수정으로 미선택; 변경 이력 참조"
            candidates.append(candidate)
            if field in summary_fields:
                rfp["project_summary"][summary_fields[field]] = candidate["value"]
            if field in {"budget_krw", "estimated_price_krw"}:
                text_key = "budget_original_text" if field == "budget_krw" else "estimated_price_original_text"
                rfp["project_summary"][text_key] = candidate["source_excerpt"]
            source_key = "notice_pdf_path" if candidate["source_document"] == "notice_pdf" else "pdf_path"
            evidence = Evidence(document=Path(state[source_key]).name, source_document=candidate["source_document"],
                                pdf_page=candidate["source_page"], section="담당자 수정 근거",
                                excerpt=candidate["source_excerpt"])
            rfp["project_summary"].setdefault("evidence", []).append(evidence.model_dump(mode="json"))
        if {"proposal_deadline", "bid_deadline"} & set(answer["corrections"]):
            rfp["project_summary"]["submission_deadline"] = (
                rfp["basic_info"]["proposal_deadline"]["value"] or rfp["basic_info"]["bid_deadline"]["value"])
        rfp = RFPAnalysisResult.model_validate(rfp).model_dump(mode="json")
        # 과거 분석·보고서는 수정 후 다시 계산해야 한다. 이전 결과는 checkpoint 이력에 남는다.
        update.update(rfp=rfp, review_decision=None, decision="human_edit_applied", human_override=None,
                      capability=None, company_evidence_candidates={}, similar_projects=[],
                      similar_projects_status="not_run: 담당자 수정 후 재검증 필요", market=None,
                      report=None, report_details=None, report_validation={}, t4_status="blocked")
    history.append(audit)
    update["review_history"] = history
    review_memory.remember(store, state, audit, answer.get("confirmed_budget_krw") if answer["action"] == "approve" else None)
    return update


def route_after_human_review(state: dict[str, Any]) -> Literal["company_match", "reverify", "end"]:
    if state.get("decision") == "human_edit_applied":
        return "reverify"
    if (state.get("decision") == "human_approved_for_continuation"
            and state.get("review_decision") == "approved" and str(state.get("review_note") or "").strip()):
        return "company_match"
    return "end"
