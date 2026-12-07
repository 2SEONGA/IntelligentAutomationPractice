"""T1.5 실패 원인별 재작업 계획. 자동 재작업은 원본 값을 확정하지 않는다."""
from __future__ import annotations

from typing import Any


# 원문에 있는 값의 T1 변환/유형 해석 문제. 서로 다른 문서의 불일치는 여기에 넣지 않는다.
INTERPRETATION_CHECKS = {"amount_normalization", "date_normalization"}


def _value(status: Any) -> str:
    return str(getattr(status, "value", status))


def plan_verification(state: dict[str, Any]) -> dict[str, Any]:
    """claim 단위로 재검색/재분석/담당자 확인을 분류한다.

    순서: 공고 식별 충돌·문서 간 충돌 → 즉시 담당자 / 해석 오류 → 재분석 / 근거 부족 → 추가 검색 / 그다음 담당자.
    담당자 판단 항목(manual)이 함께 있어도 자동 보완을 먼저 하고, 그 항목은 deferred_manual로 남겼다가
    담당자에게 넘길 때 사유에 합친다. 이전 재작업 후에도 동일 오류라면 다음 재작업을 실행하지 않는다.
    """
    verification = state.get("verification") or {}
    identity = state.get("case_identity") or {}
    if identity.get("conflicts"):
        return {"action": "human_review", "targets": [],
                "reason": "공고 식별 정보 불일치: " + "; ".join(identity["conflicts"])}
    if state.get("reanalysis_error"):
        return {"action": "human_review", "targets": [], "reason": state["reanalysis_error"]}
    if state.get("review_decision") == "approved" or verification.get("status") == "confirmed":
        return {"action": "company_match", "targets": [], "reason": "검증 또는 담당자 진행 승인"}

    attempts = state.get("reanalysis_attempts") or {}
    limit = max(0, min(int(state.get("retrieval_limit", 2)), 3))
    round_no = state.get("retrieval_round", 0)
    # conflict: 서로 다른 문서·후보가 상충 → 자동 보완으로 풀 수 없어 즉시 사람에게.
    # manual: 담당자 판단 항목(참가자격 등 human_review) → 자동 보완을 먼저 하고 마지막에 함께 넘긴다(deferred_manual).
    interpretation, missing, manual, conflict = [], [], [], []
    for category_name, category in (verification.get("categories") or {}).items():
        for claim in category.get("claims", []):
            status = _value(claim.get("status"))
            if status == "confirmed":
                continue
            target = {"category": category_name, "field": claim.get("field", ""),
                      "status": status, "queries": claim.get("retrieval_queries") or []}
            checks = claim.get("checks") or []
            interp = any(c.get("check_id") in INTERPRETATION_CHECKS and _value(c.get("status")) != "confirmed"
                         for c in checks)
            cross_source = any(_value(check.get("status")) == "conflict"
                               and check.get("check_id") not in INTERPRETATION_CHECKS for check in checks)
            if cross_source or (status == "conflict" and not interp):
                conflict.append(target)
            elif interp:
                interpretation.append(target)
            elif status == "retrieve_more":
                missing.append(target)
            else:
                manual.append(target)

    # 차단성 담당자 항목(금액·일정·자격): 미확인이면 company_match를 막는다.
    # 일반 참고 항목(그 외): 자동 보완을 먼저 하고 company_match에서 함께 확인한다.
    _BLOCKING_CATS = {"amount", "schedule", "eligibility"}
    legal_manual = [t for t in manual if t.get("category") in _BLOCKING_CATS]
    advisory_manual = [t for t in manual if t.get("category") not in _BLOCKING_CATS]

    def to_person(targets: list[dict[str, Any]], reason: str) -> dict[str, Any]:
        all_manual = legal_manual + advisory_manual
        if all_manual:
            reason += f" · 담당자 판단 항목 {len(all_manual)}건 함께 확인"
        return {"action": "human_review", "targets": targets + all_manual, "reason": reason,
                "deferred_manual": all_manual}

    # 문서 간 충돌은 다른 항목의 자동 검색 결과로 해소할 수 없다 → 즉시 사람에게.
    if conflict:
        return {"action": "human_review", "targets": conflict + legal_manual + advisory_manual,
                "reason": "원문 충돌(문서·후보 간 상충)", "deferred_manual": legal_manual + advisory_manual}
    # 자동 보완(재분석 → 추가 검색)을 담당자 판단 항목보다 먼저 한다. 한도가 남아 있을 때만.
    fresh = [item for item in interpretation
             if attempts.get(f"{item['category']}:{item['field']}", 0) < 1]
    if fresh:
        return {"action": "reanalyze", "targets": fresh, "reason": "T1 원문 값 해석 오류",
                "deferred_manual": legal_manual + advisory_manual}
    searchable = [item for item in missing if item["queries"]]
    if searchable and round_no < limit:
        return {"action": "retrieve_more", "targets": searchable, "reason": "원문 근거 부족",
                "deferred_manual": legal_manual + advisory_manual}
    if interpretation:
        return to_person(interpretation + missing, "재분석 뒤에도 원문 해석 오류가 남음")
    if missing:
        return to_person(missing, "재검색 횟수 초과 또는 자동 확인 가능한 원문 근거 없음")
    # 차단성 담당자 항목이 있으면 human_review, 없으면 company_match로 진행한다.
    if legal_manual:
        return to_person([], "법적 필수·금액·일정 담당자 확인 필요")
    if advisory_manual:
        fields = ", ".join(t.get("field", "알 수 없음") for t in advisory_manual[:3])
        more = len(advisory_manual) - 3
        reason = f"일반 참고 담당자 항목 {len(advisory_manual)}건(차단성 없음): {fields}" + (f" 외 {more}건" if more > 0 else "")
        return {"action": "company_match", "targets": [], "reason": reason, "deferred_manual": advisory_manual}
    return {"action": "company_match", "targets": [], "reason": "모든 항목 확인 완료", "deferred_manual": []}
