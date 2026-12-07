"""LangGraph T4 보고서 생성. 보고서 내용 검증은 다음 Node에서 수행한다."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from ..agent04_report import ReportWriter
from ..checklist import evaluate as _checklist_evaluate, summarize as _checklist_summarize
from ..models import CapabilityMatchingResult, DecisionStatus, ReportFinding, RFPAnalysisResult
from ..settings import PROJECT_ROOT, load_config, load_settings
from .rag_usage import build_rag_usage
from .report_adapter import build_market_result

_CHECKLIST_CFG: dict | None = None
_AWARDS_DATA: list[dict] | None = None


def _load_checklist_assets() -> tuple[dict, list[dict]]:
    global _CHECKLIST_CFG, _AWARDS_DATA
    if _CHECKLIST_CFG is None:
        _CHECKLIST_CFG = load_config("checklist")
    if _AWARDS_DATA is None:
        _awards_path = PROJECT_ROOT / "data/market/itcen_group_awards_3y.json"
        try:
            _AWARDS_DATA = (json.loads(_awards_path.read_text(encoding="utf-8")) or {}).get("awards", [])
        except Exception:
            _AWARDS_DATA = []
    return _CHECKLIST_CFG, _AWARDS_DATA


def _t3_competition_note(similar_raw: list[dict]) -> str | None:
    """T3 유사 사업 경쟁 강도. 치열하면(참여사 중앙값 ≥3개사) 조건부 Go 사유 문자열 반환."""
    counts = []
    for p in similar_raw or []:
        if not isinstance(p, dict):
            continue
        if p.get("rerank_label") in ("분야 다름", "무관"):
            continue
        try:
            n = int(float((p.get("award") or {}).get("prtcptCnum") or 0))
            if n > 0:
                counts.append(n)
        except (TypeError, ValueError):
            continue
    if not counts:
        return None
    counts.sort()
    median = counts[len(counts) // 2]
    if median >= 3:
        return f"시장 경쟁 강도 높음(유사 사업 참여사 중앙값 {median}개사) — 경쟁 전략·수익성 검토 필요"
    return None


def _structured_layer_findings(
    report,
    capability: CapabilityMatchingResult,
    similar_raw: list[dict],
) -> list[ReportFinding]:
    """3단계 판단 근거 findings: 참가 가능성 → 수행 가능성 → 사업 매력도."""
    findings = []

    # 1단계: 참가 가능성
    p = report.participation
    if p:
        if p.decision == "No-Go":
            p1 = f"법적 필수 조건 미충족 → No-Go: {', '.join(p.unmet)}" if p.unmet else "법적 필수 조건 미충족 → No-Go"
        elif p.decision == "보류":
            p1 = f"법적 필수 조건 미확인 → 보류: {', '.join(p.missing)}" if p.missing else "법적 필수 조건 정보 부족 → 보류"
        elif p.pending:
            p1 = f"법적 필수 조건 충족. 마감 전 확보 필요: {', '.join(p.pending)}"
        else:
            p1 = "법적 필수 조건 모두 충족."
        findings.append(ReportFinding(
            topic="참가 가능성 — 1단계",
            assessment=p1,
            evidence_references=["debug/01_rfp_analysis.json"],
        ))

    # 2단계: 수행 가능성
    matches = (capability.requirement_matches or []) + (capability.eligibility_matches or []) + (capability.staffing_matches or [])
    if matches:
        from collections import Counter  # noqa: PLC0415
        cnt = Counter(m.status.value for m in matches)
        p2 = (f"충족 {cnt.get('충족', 0)}/{len(matches)}건, 부분 충족 {cnt.get('부분 충족', 0)}건, "
              f"미충족 {cnt.get('미충족', 0)}건, 확인 필요 {cnt.get('확인 필요', 0)}건.")
        if cnt.get("미충족", 0):
            p2 += " 미충족 필수 요건 존재 — 수행 가능성 별도 검토 필요."
    else:
        p2 = "요구사항 대조 결과 없음."
    findings.append(ReportFinding(
        topic="수행 가능성 — 2단계",
        assessment=p2,
        evidence_references=["debug/02_capability_matching.json"],
    ))

    # 3단계: 사업 매력도
    competition = _t3_competition_note(similar_raw)
    if competition:
        p3 = competition
    elif similar_raw:
        p3 = f"유사 사업 {len(similar_raw)}건 검색. 경쟁 강도 낮음(참여사 중앙값 < 3개사)."
    else:
        p3 = "유사 사업 검색 결과 없음. 시장 경쟁 강도 미확인."
    findings.append(ReportFinding(
        topic="사업 매력도 — 3단계",
        assessment=p3,
        evidence_references=["debug/03_market_research.json"],
    ))

    return findings


def g2b_overview(state: dict[str, Any]) -> dict[str, Any] | None:
    """나라장터 공고 조회값 중 보고서 개요에 쓰는 값. RFP 요약을 덮어쓰지 않고 출처를 붙여 따로 둔다."""
    lookup = state.get("g2b_notice_lookup") or {}
    notice = lookup.get("notice") or {}
    if lookup.get("status") != "found" or not notice:
        return None
    return {"buyer": notice.get("dminsttNm") or notice.get("ntceInsttNm") or None,
            "bid_closing": notice.get("bidClseDt") or None,  # 입찰 마감. 제안서 제출기한과 같다고 보지 않는다.
            "source_url": notice.get("bidNtceDtlUrl") or None,
            "api_fields": {"buyer": "dminsttNm", "bid_closing": "bidClseDt"}}


REQUIRED_TOPICS = ("핵심 적합 요인", "핵심 리스크", "시장·경쟁 환경")


def _confirmed_budget(state: dict[str, Any], rfp: RFPAnalysisResult) -> tuple[int | None, str]:
    """T1.5가 확인한 사업금액(확인 완료 claim 값) → 없으면 T1 요약 값."""
    for claim in (((state.get("verification") or {}).get("categories") or {}).get("amount") or {}).get("claims", []):
        if claim.get("field") == "budget_krw" and claim.get("status") == "confirmed" and isinstance(claim.get("claim"), int):
            return claim["claim"], "T1.5 확인값"
    return rfp.project_summary.budget_krw, "T1 사업금액(T1.5 미확정)"


def repair_report(report, rfp: RFPAnalysisResult, state: dict[str, Any], failed: list[dict[str, Any]]):
    """직전 검증의 실패 항목으로 보고서를 보정한다. 불일치 값은 T1.5 확정값으로 다시 채우고,
    원문 근거가 없는 값은 '확인 필요'로 내린다. 반환: (보정한 보고서, 보정 내용)."""
    notes: list[str] = []
    ids = {c.get("check_id") for c in failed}
    if {"summary_budget", "budget_citation"} & ids and report.project_scale is not None:
        amount, label = _confirmed_budget(state, rfp)
        field = rfp.basic_info.budget_krw
        located = bool(field.source_page and field.source_excerpt)
        update = {"amount_krw": amount, "source_document": field.source_document,
                  "source_page": field.source_page, "source_excerpt": field.source_excerpt}
        if not located:  # 원문 근거가 없는 금액은 확정처럼 쓰지 않는다
            update.update(status="확인 필요", rationale="재생성 보정: 사업금액의 원문 근거(쪽·발췌)가 없어 '확인 필요'로 내렸습니다.")
        report = report.model_copy(update={"project_scale": report.project_scale.model_copy(update=update)})
        notes.append(f"사업금액을 {label} {amount if amount is not None else '없음'}(으)로 다시 채움"
                     + ("" if located else ", 원문 근거가 없어 '확인 필요'로 내림"))
    if "budget_evidence" in ids and report.project_scale is not None:
        # 원문 근거가 없는 금액: 재생성에서도 같은 오류가 나지 않도록 '확인 필요' 상태로 내린다.
        field = rfp.basic_info.budget_krw
        if not (field.source_page and str(field.source_excerpt or "").strip()):
            current_status = str(report.project_scale.status or "").strip()
            if current_status != "확인 필요":
                report = report.model_copy(update={"project_scale": report.project_scale.model_copy(
                    update={"status": "확인 필요",
                            "rationale": "재생성 보정: 사업금액의 원문 근거(쪽·발췌)가 없어 '확인 필요'로 내렸습니다."}
                )})
                notes.append("원문 근거 없는 사업금액을 '확인 필요'로 내림(budget_evidence 오류 재발 방지)")
    if "report_sections" in ids:
        present = {f.topic for f in report.key_findings}
        for topic in REQUIRED_TOPICS:
            if topic not in present:
                report.key_findings.append(ReportFinding(topic=topic, assessment="확인 필요(재생성 보정: 원문 근거가 있는 내용을 찾지 못함)",
                                                         evidence_references=["State.rfp"]))
                notes.append(f"빠진 요약 영역 '{topic}'을 '확인 필요'로 추가")
    if "source_references" in ids:
        from ..policy import SOURCE_ARTIFACTS  # noqa: PLC0415
        allowed = set(SOURCE_ARTIFACTS) | {"State.rfp", "State.capability", "State.market"}
        removed = 0
        for finding in report.key_findings:
            kept = [ref for ref in finding.evidence_references if ref.split(" > ", 1)[0] in allowed]
            removed += len(finding.evidence_references) - len(kept)
            finding.evidence_references = kept or ["State.rfp"]
        if removed:
            notes.append(f"출처를 확인할 수 없는 참조 {removed}건 제거")
    other = sorted(ids - {"summary_budget", "budget_citation", "report_sections", "source_references"})
    if other:
        notes.append("앞 단계 결과로 보고서 상세를 다시 만들어 대조: " + ", ".join(other))
    if notes:
        report.key_findings.append(ReportFinding(topic="보고서 재생성 보정", assessment="; ".join(notes),
                                                 evidence_references=["State.rfp"],
                                                 action="보정한 값은 원문으로 다시 확인"))
    return report, notes


def generate_t4_report(state: dict[str, Any]) -> dict[str, Any]:
    """T2 완료·T1.5 통과 여부를 재확인하고 보고서 초안을 State에 남긴다."""
    verification = state.get("verification") or {}
    human_approved = (
        state.get("review_decision") == "approved"
        and bool(str(state.get("review_note") or "").strip())
    )
    t2_complete = state.get("decision") in {
        "company_matching_complete", "human_approved_company_matching_complete",
    }
    if not t2_complete or (verification.get("status") != "confirmed" and not human_approved):
        # T4를 직접 호출해도 기존 검증 게이트를 건너뛰지 못하게 한다.
        return {"report": None, "report_details": None, "market": None, "t4_status": "blocked",
                "errors": [*state.get("errors", []), "T4: T1.5 검토 또는 T2 완료 조건 미충족"]}

    try:
        if not state.get("rfp"):
            raise ValueError("T1 RFP 분석 결과가 없습니다.")
        rfp = RFPAnalysisResult.model_validate(state.get("rfp") or {})
        capability = CapabilityMatchingResult.model_validate(state.get("capability") or {})
        # 이 시각은 후보를 보고서 입력으로 확인·변환한 시각이며, 외부 재조회 시각이 아니다.
        market = build_market_result(
            state.get("similar_projects") or [],
            state.get("similar_projects_status", "not_run"),
            checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        notice = RFPAnalysisResult.model_validate(state["notice_pdf_analysis"]) if state.get("notice_pdf_analysis") else None
        report = ReportWriter(load_settings()).write(
            rfp, capability, market, company_path=state.get("company_path"), notice=notice,
            t15_conditions=(state.get("verification") or {}).get("conditions") or [])
    except (ValidationError, ValueError) as exc:
        return {"report": None, "report_details": None, "market": None, "t4_status": "failed",
                "errors": [*state.get("errors", []), f"T4 입력·생성 오류: {exc}"]}

    # 재생성(t4_route regenerate) 때는 직전 검증의 실패 항목을 입력으로 받아 보고서를 보정한다.
    regeneration_notes: list[str] = []
    if int(state.get("report_attempts") or 0) > 0:
        failed = [c for c in (state.get("report_validation") or {}).get("checks", []) if c.get("status") == "failed"]
        report, regeneration_notes = repair_report(report, rfp, state, failed)

    # T3 경쟁 강도: Go 판정이면 경쟁이 치열한 경우 조건부 Go로 조정한다.
    similar_raw = state.get("similar_projects") or []
    competition_note = _t3_competition_note(similar_raw) if rfp.market_research_allowed else None
    if competition_note and report.decision_status == DecisionStatus.GO:
        report.decision_status = DecisionStatus.CONDITIONAL
        report.bid_conditions.append(competition_note)
        report.executive_summary = (
            f"법적 필수 조건을 모두 충족했으나 {competition_note.split('—')[0].strip()}입니다. "
            "경쟁 전략 및 수익성을 검토 후 최종 판단하세요."
        )

    # 기존 Writer의 시장 요약이 검색 후보를 확정 사실처럼 표현하지 않게 보완한다.
    if market.similar_projects:
        for finding in report.key_findings:
            if finding.topic == "시장·경쟁 환경":
                finding.assessment = (
                    f"유사사업 검색 후보 {len(market.similar_projects)}건. "
                    "원문 유사성과 낙찰정보 연결은 확인 필요."
                    if rfp.market_research_allowed else
                    "시장분석 허용 조건 미충족. T3 검색 후보는 별도 참고자료이며 판단에 사용하지 않았습니다."
                )

    # 3단계 판단 근거 findings: 참가 가능성 → 수행 가능성 → 사업 매력도
    for finding in _structured_layer_findings(report, capability, similar_raw):
        report.key_findings.append(finding)

    # 체크리스트 종합 평가 → T4 판정 통합
    try:
        _cfg, _awards = _load_checklist_assets()
        _items = _checklist_evaluate(
            report.model_dump(mode="json"), rfp.model_dump(mode="json"),
            capability.model_dump(mode="json"), _cfg, _awards, state,
        )
        _summary = _checklist_summarize(_items, _cfg)
        _ko = _summary.get("knockout_result", "")
        _rec = _summary.get("recommendation", "")
        _score = _summary.get("score", 0)
        _score_max = _summary.get("score_max", 0)
        # K1-K4 필수 조건 불합격이면 최종 판정도 No-Go로 확정한다
        if _ko == "No-Go" and report.decision_status != DecisionStatus.NO_GO:
            report.decision_status = DecisionStatus.NO_GO
            report.bid_conditions.insert(0, "체크리스트 K1-K4 불합격 → No-Go (필수 조건 미충족)")
        # 보류 권고는 판정을 바꾸지 않고 미결정 항목을 조건에만 남긴다(데이터 부족 보류와 경계 점수 보류 구분 불가)
        elif _rec == "보류" and _summary.get("undetermined", 0) > 0 and report.decision_status == DecisionStatus.GO:
            report.bid_conditions.append(f"체크리스트 미결정 항목 {_summary['undetermined']}건 — 확인 후 최종 판단")
        _score_note = f"{_score}/{_score_max}점" if _score_max else f"{_score}점"
        report.key_findings.append(ReportFinding(
            topic="체크리스트 종합 평가",
            assessment=f"K1-K4 {_ko or '확인 필요'}, 종합 {_score_note}, 권고: {_rec or '확인 필요'}",
            evidence_references=["debug/01_rfp_analysis.json", "debug/02_capability_matching.json"],
            action="State.checklist의 항목별 근거와 원문 대조",
        ))
    except Exception:
        pass  # 체크리스트 통합 실패 시 보고서 생성은 계속

    report.key_findings.append(ReportFinding(
        topic="LangGraph 보고서 검증 상태",
        assessment="T4 초안 생성 완료. 보고서 내용 검증은 아직 수행하지 않았습니다.",
        evidence_references=["State.rfp", "State.capability", "State.market"],
        action="후속 보고서 검증 Node에서 값·근거·확인 필요 사항을 대조",
    ))
    if human_approved and verification.get("status") != "confirmed":
        report.bid_conditions.append(
            "담당자 승인으로 후속 분석을 진행했으며, T1.5의 미확인 항목이 자동 확정된 것은 아닙니다."
        )
    agent23 = state.get("agent23_evaluation")
    if agent23 is not None:
        pending = [item for item in agent23.get("checks", []) if item.get("status") == "needs_review"]
        report.key_findings.append(ReportFinding(
            topic="T2·T3 후속 분석 검증",
            assessment=f"검증 상태: {agent23.get('status', '확인 필요')}. 담당자 확인 항목 {len(pending)}건.",
            evidence_references=["State.capability", "State.market"],
            action="State.agent23_evaluation의 항목별 근거와 원본 자료 확인",
        ))
        if pending:
            # T2·T3 근거 평가는 근거 감사(검증 메모)이지 판정이 아니다. 판정(decision_status)은 바꾸지 않고
            # 확인할 항목만 보고서 조건에 남긴다. 판정을 덮어쓰면 명확한 No-Go까지 보류가 된다.
            report.bid_conditions.append(
                f"T2·T3 근거 평가에서 담당자 확인 항목 {len(pending)}건이 있습니다. 판정은 유지하되 해당 근거를 원본으로 확인하세요.")
    return {"market": market.model_dump(mode="json"),
            "report": report.model_dump(mode="json"),
            # 요약문에 생략될 수 있는 값과 원문 근거를 구조화 보고서에 함께 보존한다.
            "report_details": {
                "project_summary": rfp.project_summary.model_dump(mode="json"),
                "basic_info": rfp.basic_info.model_dump(mode="json"),
                "eligibility_requirements": [x.model_dump(mode="json") for x in rfp.eligibility_requirements],
                "company_analysis": capability.model_dump(mode="json"),
                "market_analysis": market.model_dump(mode="json"),
                **({"agent23_evaluation": deepcopy(agent23)} if agent23 is not None else {}),
                **({"g2b_overview": g2b_overview(state)} if g2b_overview(state) else {}),
                "rag_usage": build_rag_usage(state),  # RAG 검색 근거 → 판단 반영
                **({"regeneration_notes": regeneration_notes} if regeneration_notes else {}),
            },
            "t4_status": "generated_pending_validation",
            **({"report_regeneration_notes": regeneration_notes} if regeneration_notes else {})}
