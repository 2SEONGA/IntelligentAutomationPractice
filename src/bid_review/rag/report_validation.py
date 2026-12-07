"""T4 구조화 보고서의 값 전달·근거 보존 검사. 원문의 진위 판정은 하지 않는다."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from ..models import BidReviewReport, CapabilityMatchingResult, MarketResearchResult, RFPAnalysisResult
from ..policy import SOURCE_ARTIFACTS
from .report_adapter import build_market_result
from .report_nodes import g2b_overview


def validate_t4_report(state: dict[str, Any]) -> dict[str, Any]:
    """불일치는 failed, 근거·판단 보완 필요는 needs_review로 별도 기록한다."""
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    checks: list[dict[str, str]] = []

    def add(check_id: str, status: str, detail: str, *, blocking: bool | None = None) -> None:
        """blocking: 이 항목이 남으면 보고서를 그대로 끝낼 수 없음. failed는 항상 차단성, needs_review는 지정한 것만."""
        checks.append({"check_id": check_id, "status": status, "detail": detail,
                       "blocking": status == "failed" if blocking is None else blocking})

    def finish(status: str, report: BidReviewReport | None = None) -> dict[str, Any]:
        update: dict[str, Any] = {"report_validation": {
            "status": status, "checked_at": checked_at, "checks": checks,
            "advisories": [x for x in checks if x["status"] == "needs_review" and not x["blocking"]],
            "scope": "구조화 데이터 일치·근거 보존 검사. 자연어 전체의 의미·원문 진위·입찰 자격 확정은 범위 밖.",
        }}
        if status != "not_run":
            update["t4_status"] = {
                "failed": "generated_validation_failed",
                "needs_review": "generated_review_required",
                "passed": "generated_consistency_checked",
            }[status]
        if report is not None:
            for finding in report.key_findings:
                if finding.topic == "LangGraph 보고서 검증 상태":
                    finding.assessment = {
                        "failed": "구조화 보고서 불일치 발견. 최종본으로 사용하기 전에 수정이 필요합니다.",
                        "needs_review": "구조화 값 대조 완료. 근거·판단 보완이 필요한 항목이 남아 있습니다.",
                        "passed": "구조화 값·근거 보존 검사 통과. 원문 사실과 최종 판단은 담당자가 확인합니다.",
                    }[status]
                    finding.action = "State.report_validation의 항목별 결과와 원문 근거 확인"
            update["report"] = report.model_dump(mode="json")
        return update

    if state.get("t4_status") in {"blocked", "failed"}:
        add("generation", "not_run", "T4 생성이 차단되거나 실패하여 내용 검증을 생략했습니다.")
        return finish("not_run")

    try:
        for key in ("rfp", "capability", "market", "report", "report_details"):
            if not isinstance(state.get(key), dict) or (not state[key] and key != "market"):
                raise ValueError(f"필수 입력 {key} 누락 또는 잘못된 형식")
        rfp = RFPAnalysisResult.model_validate(state["rfp"])
        capability = CapabilityMatchingResult.model_validate(state["capability"])
        market = MarketResearchResult.model_validate(state["market"])
        report = BidReviewReport.model_validate(state["report"])
    except (ValidationError, ValueError) as exc:
        add("schema", "failed", str(exc))
        return finish("failed")
    add("schema", "passed", "기존 분석·보고서 모델 형식 확인")

    expected = {
        "project_summary": rfp.project_summary.model_dump(mode="json"),
        "basic_info": rfp.basic_info.model_dump(mode="json"),
        "eligibility_requirements": [x.model_dump(mode="json") for x in rfp.eligibility_requirements],
        "company_analysis": capability.model_dump(mode="json"),
        "market_analysis": market.model_dump(mode="json"),
    }
    for key, value in expected.items():
        same = key in state["report_details"] and state["report_details"][key] == value
        add(key, "passed" if same else "failed", f"{key}: 앞 단계 결과와 보고서 상세 값·근거 대조")
    if "agent23_evaluation" in state:
        evaluation = state["agent23_evaluation"]
        same = state["report_details"].get("agent23_evaluation") == evaluation
        add("agent23_transfer", "passed" if same else "failed", "T2·T3 평가 결과의 보고서 상세 전달 일치")
        add("agent23_evidence", "passed" if evaluation.get("status") == "passed" else "needs_review",
            "T2·T3 근거 평가 상태: " + str(evaluation.get("status", "누락"))
            + (f" (참고 항목 {len(evaluation.get('advisories') or [])}건)" if evaluation.get("advisories") else ""),
            blocking=evaluation.get("status") not in {"passed", None})

    overview = g2b_overview(state)
    if overview or "g2b_overview" in state["report_details"]:
        same = state["report_details"].get("g2b_overview") == overview
        add("g2b_overview", "passed" if same else "failed", "보고서 개요의 나라장터 발주기관·입찰 마감과 공고 조회값 대조")

    amount = rfp.project_summary.budget_krw
    scale_ok = report.project_scale is not None and report.project_scale.amount_krw == amount
    add("summary_budget", "passed" if scale_ok else "failed", "요약 보고서의 사업규모 금액과 T1 사업금액 대조")
    if report.project_scale is not None:
        field = rfp.basic_info.budget_krw
        scale = report.project_scale
        same_source = (scale.source_document, scale.source_page, scale.source_excerpt) == (
            field.source_document, field.source_page, field.source_excerpt)
        add("budget_citation", "passed" if same_source else "failed", "사업금액 근거 문서·페이지·발췌 보존 확인")
    budget_field = rfp.basic_info.budget_krw
    human_budget = budget_field.source_excerpt.startswith("담당자 직접 입력:")
    if amount is None or not (budget_field.source_page and budget_field.source_excerpt.strip()):
        if human_budget and amount is not None:  # 담당자가 원문을 보고 직접 확정한 금액: 차단하지 않고 참고로 남긴다
            add("budget_evidence", "needs_review", f"사업금액은 담당자 직접 입력값({amount:,}원)입니다. 원문 쪽은 기록되지 않았습니다.",
                blocking=False)
        else:
            add("budget_evidence", "needs_review", "사업금액 또는 원문 페이지·발췌 확인 필요", blocking=True)
    if amount is not None and rfp.basic_info.budget_krw.value != amount:
        add("t1_budget_consistency", "needs_review", "T1 사업 개요와 기본정보 금액이 다르거나 한쪽이 미확인입니다.", blocking=True)
    basic = rfp.basic_info
    notice_basic = ((state.get("notice_pdf_analysis") or {}).get("basic_info") or {})  # 마감일은 보통 입찰공고문에 있다
    deadline_ok = any(field.value and field.source_page for field in (basic.proposal_deadline, basic.bid_deadline)) \
        or any((notice_basic.get(key) or {}).get("value") and (notice_basic.get(key) or {}).get("source_page")
               for key in ("proposal_deadline", "bid_deadline")) \
        or bool((g2b_overview(state) or {}).get("bid_closing"))
    add("deadline_evidence", "passed" if deadline_ok else "needs_review",
        "제안서·입찰 마감일 원문 근거(제안요청서·입찰공고문 또는 나라장터 입찰 마감) 확인" if deadline_ok
        else "제안서·입찰 마감일의 원문 근거가 없습니다(나라장터 입찰 마감도 없음).", blocking=not deadline_ok)
    if (state.get("case_identity") or {}).get("conflicts"):
        add("case_identity", "needs_review", "공고 식별 정보 불일치: " + "; ".join(state["case_identity"]["conflicts"]), blocking=True)
    participation = report.participation
    if participation and participation.unmet:
        add("participation_unmet", "needs_review",
            "법적 참가자격 미충족 의심: " + ", ".join(participation.unmet) + " (No-Go 근거, 담당자가 원문으로 확인)",
            blocking=report.decision_status.value != "No-Go")  # 이미 No-Go로 판정했으면 결론과 일치 → 참고

    if not rfp.eligibility_requirements:
        add("eligibility_evidence", "needs_review", "참가자격 항목을 찾지 못했습니다.", blocking=True)
    elif any(not x.evidence.is_located() for x in rfp.eligibility_requirements):
        add("eligibility_evidence", "needs_review", "일부 참가자격 항목의 원문 위치가 특정되지 않았습니다.", blocking=False)

    # State.market과 보고서가 함께 바뀐 경우에도 원래 T3 후보와 다시 대조한다.
    expected_market = build_market_result(
        state.get("similar_projects") or [], state.get("similar_projects_status", "not_run"),
        checked_at=checked_at,
    ).model_dump(mode="json")
    actual_market = market.model_dump(mode="json")
    for payload in (expected_market, actual_market):
        for item in payload["similar_projects"]:
            item.pop("checked_at", None)  # 변환 시각은 사실 내용 비교 대상이 아니다.
    add("t3_candidates", "passed" if expected_market == actual_market else "failed",
        "공고 출처·유사사업 후보·미확인 사항을 원래 T3 결과와 대조")
    if market.unknown_items:
        add("market_evidence", "needs_review", " / ".join(market.unknown_items), blocking=False)

    verification_status = (state.get("verification") or {}).get("status")
    if verification_status != "confirmed":
        approved = state.get("review_decision") == "approved" and bool(str(state.get("review_note") or "").strip())
        add("t15_gate", "needs_review" if approved else "failed",
            "담당자 승인 후 진행했으나 미확인 항목은 유지됩니다." if approved else "T1.5 미통과·승인 기록 없음",
            blocking=not approved)  # 담당자가 이미 승인한 미확인 항목은 참고
    if state.get("decision") not in {"company_matching_complete", "human_approved_company_matching_complete"}:
        add("t2_gate", "failed", "T2 완료 상태가 아닙니다.")
    if capability.human_review_items or capability.evidence_limitations:
        add("company_evidence", "needs_review", "회사 분석의 담당자 확인사항·근거 한계가 남아 있습니다.", blocking=False)
    matches = capability.requirement_matches + capability.eligibility_matches + capability.staffing_matches
    if not matches or any(
        x.status.value != "충족" or not x.company_evidence or any(
            not (e.document.strip() and e.section.strip() and e.excerpt.strip()) or e.verification_required
            for e in x.company_evidence
        ) for x in matches
    ):
        add("company_matches", "needs_review", "회사 요건별 판단·증빙에 확인이 필요한 항목이 있습니다.", blocking=False)

    # 논리 일관성: T1.5가 확인한 금액이 있는데 보고서 project_scale에 '확인 필요' 상태면 모순
    t15_confirmed_budget = None
    for _claim in (((state.get("verification") or {}).get("categories") or {}).get("amount") or {}).get("claims", []):
        if _claim.get("field") == "budget_krw" and _claim.get("status") == "confirmed" and isinstance(_claim.get("claim"), int):
            t15_confirmed_budget = _claim["claim"]
            break
    if t15_confirmed_budget is not None and report.project_scale is not None:
        if str(report.project_scale.status or "").strip() == "확인 필요":
            add("t15_budget_consistency", "needs_review",
                f"T1.5에서 사업금액 {t15_confirmed_budget:,}원을 확인했는데 보고서 project_scale이 '확인 필요' 상태입니다. "
                "budget_evidence 체크와 함께 원문 근거를 확인하세요.",
                blocking=False)  # 기존 budget_evidence 체크로도 잡히므로 흐름은 막지 않는다

    # 논리 일관성: participation.decision과 decision_status 모순 감지
    p = report.participation
    if p is not None:
        if p.decision == "No-Go" and report.decision_status.value != "No-Go":
            add("participation_decision_consistency", "needs_review",
                f"참가자격 판정은 No-Go인데 최종 판정은 {report.decision_status.value}입니다. "
                "법적 필수 조건 미충족이면 최종 판정도 No-Go여야 합니다.",
                blocking=False)  # 판정 경로는 agent04_report가 이미 처리; 불일치 감지만 참고로 남긴다
        elif p.decision == "보류" and report.decision_status.value not in {"No-Go", "보류"}:
            add("participation_hold_consistency", "needs_review",
                f"참가자격 판정은 보류인데 최종 판정은 {report.decision_status.value}입니다. "
                "법적 필수 조건 미확인이면 최종 판정도 보류 또는 No-Go여야 합니다.",
                blocking=False)

    topics = {x.topic for x in report.key_findings}
    required_topics = {"핵심 적합 요인", "핵심 리스크", "시장·경쟁 환경", "LangGraph 보고서 검증 상태"}
    add("report_sections", "passed" if required_topics <= topics else "failed", "필수 요약 영역 누락 검사")
    allowed = set(SOURCE_ARTIFACTS) | {"State.rfp", "State.capability", "State.market"}
    refs_ok = all(ref.split(" > ", 1)[0] in allowed
                  for finding in report.key_findings for ref in finding.evidence_references)
    add("source_references", "passed" if refs_ok else "failed",
        "보고서 참조 식별자 검사. 실제 debug 파일 저장·존재 여부는 아직 검사하지 않습니다.")

    # 독립 검증: T1.5 자동 수정값이 보고서에 반영됐는지 확인
    _amount_claims = (((state.get("verification") or {}).get("categories") or {}).get("amount") or {}).get("claims", [])
    for _claim in _amount_claims:
        for _chk in _claim.get("checks", []):
            if _chk.get("check_id") == "auto_correct_amount" and str(_chk.get("status", "")) == "confirmed":
                _corrected = _claim.get("claim")
                if isinstance(_corrected, int) and report.project_scale is not None:
                    if report.project_scale.amount_krw != _corrected:
                        add("t15_correction_applied", "needs_review",
                            f"T1.5가 사업금액을 {_corrected:,}원으로 자동 수정했지만 보고서 project_scale에 "
                            f"{report.project_scale.amount_krw:,}원이 남아 있습니다. 금액을 확인하세요.",
                            blocking=False)

    # 독립 검증: No-Go 판정의 사실적 근거 확인 (참가자격 미충족 없이 No-Go면 근거 불명확)
    if report.decision_status.value == "No-Go":
        _has_no_go_basis = (
            (participation is not None and bool(participation.unmet)) or
            any("No-Go" in (f.assessment or "") or "불합격" in (f.assessment or "")
                for f in report.key_findings if f.topic == "체크리스트 종합 평가")
        )
        if not _has_no_go_basis:
            add("no_go_factual_basis", "needs_review",
                "No-Go 판정이지만 참가자격 미충족 항목이나 체크리스트 불합격 근거가 없습니다. "
                "No-Go 사유를 원문에서 확인하세요.",
                blocking=False)

    # 독립 검증: 체크리스트 종합 평가 finding과 보고서 판정 교차 검증
    _checklist_finding = next((f for f in report.key_findings if f.topic == "체크리스트 종합 평가"), None)
    if _checklist_finding is not None:
        _assessment = _checklist_finding.assessment or ""
        if "K1-K4 No-Go" in _assessment and report.decision_status.value != "No-Go":
            add("checklist_ko_inconsistency", "needs_review",
                f"체크리스트 K1-K4 불합격인데 최종 판정은 {report.decision_status.value}입니다. "
                "필수 조건 미충족 사유를 확인하고 판정을 재검토하세요.",
                blocking=False)
    elif report.decision_status.value == "Go":
        add("checklist_integration", "needs_review",
            "체크리스트 종합 평가 finding이 없습니다. T4 판정 전 K1-K4 필수 항목을 확인하세요.",
            blocking=False)

    # 상태는 차단성 항목으로만 정한다. 참고 항목(advisories)은 보고서·결재 화면에 표시하고 흐름을 막지 않는다.
    blocking = [x for x in checks if x["blocking"]]
    status = ("failed" if any(x["status"] == "failed" for x in blocking)
              else "needs_review" if any(x["status"] == "needs_review" for x in blocking) else "passed")
    return finish(status, report)
