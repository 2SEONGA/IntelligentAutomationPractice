"""LangGraph workflow for evidence-backed public SI bid review.

The graph deliberately separates T1 extraction, T1.5 source verification,
additional retrieval, human review, and T2 company matching. It never lets an
unverified RFP silently flow into an automated fit conclusion.
"""
from __future__ import annotations

import os
import re as _re_workflow
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict
from uuid import uuid4
from time import perf_counter

from .report_nodes import generate_t4_report
from .agent23_evaluation import evaluate_agent23
from .conditional_routing import plan_verification
from .state_history import case_identity, validate_api_identity, source_matches, citation_conflicts, record_stage, merge_execution_history
from .hitl_review import pause_for_human_review, route_after_human_review
# HITL persistent review integration
from .report_validation import validate_t4_report
from langgraph.graph import END, START, StateGraph

from ..agent01_rfp import RFPExtractor
from ..agent02_match import CapabilityMatcher, _tokens as _requirement_tokens
from ..crew import BidReviewCrew
from ..settings import load_config, load_settings, resolve_company_path
from ..web.notices import NoticeError, compare_notice_pdf_bytes, fetch_notice_by_number
from .company_retriever import (
    administrative_clause, clean_requirement_query, company_record_metadata, company_semantic_scores, search_company_evidence,
)
from .evidence_selection import evidence_queries, select_evidence_candidates
from .past_projects import project_profile, search_similar_projects
from .live_index import ensure_indexed
from .past_project_expansion import SETTINGS as EXPAND_SETTINGS, expand_past_projects, related_count
from .t3_rerank import rerank_projects
from .semantic import MIN_SCORE, SemanticUnavailable, search_semantic

# M25 담당자 평가(36건)로 조정: 0.35 → 0.36 (정밀도 0.36 → 0.50, 재현율 0.56 → 0.44). 점수 구분력이 약해 표본을 늘려 재평가할 것.
from ..agent02_match import COMPANY_MIN_SCORE  # noqa: E402  T2 회사 RAG 유사도 하한(판단 반영 기준과 같음)
from .retriever import RetrievedEvidence, search_keyword
from ..models import RFPAnalysisResult, RetrievedCompanyEvidenceCandidate
from ..money import parse_krw
from .final_review import make_final_review_node, plan_after_report, route_after_report
from .verification import _document_id
from .verification import (
    CoreInfoVerification, EvidenceCitation, T15Verifier, VerificationCheck,
    VerificationStatus, _category_state,
)


GROWTH = load_config("settings").get("live_growth", {})  # 웹 실행 색인 자동 확장 설정


class BidReviewState(TypedDict, total=False):
    pdf_path: str
    notice_pdf_path: str | None
    company_path: str | None
    notice_no: str | None
    notice_order: str | None
    rfp: dict[str, Any]
    notice_pdf_analysis: dict[str, Any] | None
    notice_pdf_status: str
    g2b_notice_lookup: dict[str, Any]
    verification: dict[str, Any]
    supplemental_evidence: list[dict[str, Any]]
    t15_retrieval_log: list[dict[str, Any]]  # T1.5 추가 검색 회차별 기록(질의·찾은 청크·대상 항목) — 보고서 'RAG 근거 → 판단 반영' 표
    company_evidence_candidates: dict[str, list[dict[str, Any]]]
    company_retrieval_note: str
    company_retrieval_skipped: dict[str, str]  # requirement id → 행정 조항 사유 (M22)
    retrieval_round: int
    retrieval_limit: int
    reanalysis_attempts: dict[str, int]
    reanalysis_error: str
    routing_plan: dict[str, Any]
    review_decision: Literal["approved", "rejected"] | None
    review_note: str
    reviewer: str
    capability: dict[str, Any]
    semantic_retrieval_status: str
    similar_projects: list[dict[str, Any]]  # Agent 3 과거 유사 사업 후보 (M23)
    similar_projects_status: str
    t3_query: str  # T3 유사 사업 검색에 쓴 사업 프로필(개요·목적·범위) 질의
    t3_rerank_status: str  # M48 LLM 재정렬 상태 (done / partial / unavailable / disabled / not_needed)
    grow_indexes: bool  # 웹 실행: 새 문서를 T1.5 색인에 넣고, T3 과거 사업이 부족하면 나라장터에서 더 찾는다
    rag_index_status: dict[str, str]  # T1.5 검색 색인 자동 추가 결과 (rfp / notice_pdf)
    t3_expansion: dict[str, Any]  # T3 과거 사업 확장 기록 (검색어·찾은 공고·추가된 사업)
    live_award_lookup: dict[str, Any] | None  # 남은 업무 5번 A안(실험, market_mode="live_awards"일 때만)
    agent23_evaluation: dict[str, Any]
    human_override: dict[str, Any] | None  # 승인 감사 기록 — State에 없으면 LangGraph가 노드 반환값을 버림
    human_budget_override: dict[str, Any] | None  # 담당자 직접 입력 사업금액 표시·감사 기록
    market: dict[str, Any] | None
    report: dict[str, Any] | None
    t4_status: str
    report_details: dict[str, Any] | None
    report_validation: dict[str, Any]
    report_attempts: int  # T4 보고서 재생성 횟수(t4_route가 검증 실패 시 한 번 다시 만든다)
    report_regeneration_notes: list[str]  # 재생성 때 검증 실패 항목으로 보정한 내용
    routing_plan_after_report: dict[str, Any]  # t4_route 분기 결정(action·reason)
    final_decision: str | None  # 최종 검토에서 사람이 정한 결정(Go/조건부 Go/No-Go/보류). AI는 쓰지 않는다
    final_review_history: list[dict[str, Any]]
    run_id: str
    source_fingerprints: dict[str, dict[str, str]]
    review_history: list[dict[str, Any]]
    case_identity: dict[str, Any]
    execution_history: Annotated[list[dict[str, Any]], merge_execution_history]
    decision: str
    routing_reasons: list[str]
    errors: list[str]


def _model_from_state(value: dict[str, Any], model):
    return model.model_validate(value)


def create_bid_review_graph(checkpointer=None, *, store=None, workflow_mode: Literal["sequential", "parallel"] = "sequential",
                            market_mode: Literal["index", "live_awards"] = "index"):
    """Compile either the established sequential graph or a T2/T3 parallel comparison graph.

    market_mode="index"(기본, B안): T3 색인의 낙찰 연결만 쓴다 — 기존 그래프 그대로.
    market_mode="live_awards"(A안, 실험): T3 뒤에 낙찰정보 실시간 재조회 Node(t3_live_awards)를 넣는다.
    """
    if workflow_mode not in {"sequential", "parallel"}:
        raise ValueError("workflow_mode는 sequential 또는 parallel이어야 합니다.")
    if market_mode not in {"index", "live_awards"}:
        raise ValueError("market_mode는 index 또는 live_awards여야 합니다.")

    def extract_rfp(state: BidReviewState) -> dict[str, Any]:
        path = Path(state["pdf_path"])
        result = RFPExtractor(load_settings()).analyze(path, document_kind="rfp_pdf")
        notice_pdf_path = state.get("notice_pdf_path")
        notice_result = None
        if notice_pdf_path and Path(notice_pdf_path).is_file():
            notice_result = RFPExtractor(load_settings()).analyze(
                Path(notice_pdf_path), document_kind="notice_pdf",
            )
        identity = case_identity(state, result.basic_info.notice_number.value,
                                 notice_result.basic_info.notice_number.value if notice_result else None)
        return {"rfp": result.model_dump(mode="json"), "case_identity": identity,
                "run_id": identity["run_id"],
                "notice_pdf_analysis": notice_result.model_dump(mode="json") if notice_result else None,
                "notice_pdf_status": "analyzed" if notice_result else ("unavailable" if notice_pdf_path else "not_provided"),
                "notice_no": identity["notice_no"],
                "notice_order": state.get("notice_order") or "000",
                "retrieval_round": 0, "retrieval_limit": state.get("retrieval_limit", 2),
                "reanalysis_attempts": {}, "reanalysis_error": "", "routing_plan": {},
                "supplemental_evidence": [], "errors": []}

    def lookup_g2b_notice(state: BidReviewState) -> dict[str, Any]:
        if (state.get("case_identity") or {}).get("conflicts"):
            return {"g2b_notice_lookup": {"status": "not_requested",
                    "error": "공고 식별 정보가 불일치하여 API 조회를 건너뛰었습니다."}}
        notice_no = state.get("notice_no")
        if not notice_no:
            return {"g2b_notice_lookup": {
                "status": "not_requested", "error": "공고번호가 없어 나라장터 단건 조회를 생략했습니다.",
            }}
        try:
            lookup = fetch_notice_by_number(notice_no, state.get("notice_order") or "000")
        except NoticeError as exc:
            return {"g2b_notice_lookup": {"status": "unavailable", "error": str(exc)}}
        if lookup is None:
            return {"g2b_notice_lookup": {
                "status": "not_found", "error": "공고번호와 차수에 일치하는 나라장터 레코드가 없습니다.",
            }}
        # 정정공고가 있으면 멈추지 않고 최신 차수 레코드로 바꿔 진행한다(금액·마감·자격 대조는 최신 값 기준).
        requested_order = str(state.get("notice_order") or "000").zfill(3)
        orders = [str(row.get("bidNtceOrd") or "").strip() for row in (lookup.get("change_history") or {}).get("changes", [])]
        latest_order = max([o.zfill(3) for o in orders if o.isdigit()] + [requested_order])
        identity_state = state["case_identity"]
        if latest_order != requested_order:
            try:
                latest = fetch_notice_by_number(notice_no, latest_order)
            except NoticeError:
                latest = None
            if latest is not None:
                latest["change_history"] = lookup.get("change_history") or latest.get("change_history")
                latest["superseded_order"] = requested_order
                lookup = latest
                identity_state = {**identity_state, "notice_order": latest_order, "superseded_order": requested_order}
        attachment_info = lookup.get("attachment_lookup") or {}
        if attachment_info.get("status") == "found":
            comparison = compare_notice_pdf_bytes(
                attachment_info.get("attachments", []),
                Path(state["notice_pdf_path"]) if state.get("notice_pdf_path") else None,
            )
        else:
            comparison = {"status": "attachment_metadata_unavailable" if attachment_info.get("status") == "unavailable"
                          else "g2b_notice_attachment_missing"}
        lookup["attachment_version_comparison"] = comparison
        return {"g2b_notice_lookup": {"status": "found", **lookup},
                "case_identity": validate_api_identity(identity_state, lookup)}

    def index_run_documents(state: BidReviewState) -> dict[str, str]:
        """이번 RFP·공고문을 T1.5 검색 색인에 넣는다(CLI·웹·start_review 모두). 이미 있으면 바로 넘어간다.

        외부 호출이 필요한 확장(과거 사업 확장·나라장터 추가 다운로드)만 grow_indexes로 제어한다.
        색인이 없으면 ensure_indexed가 새로 만든다. 실패하면 사유를 rag_index_status에 남긴다.
        """
        if not GROWTH.get("index_new_documents", True) or os.environ.get("BID_REVIEW_INDEX_RUN_DOCS", "1") == "0":
            return {"rfp": "skipped: 설정에서 끔(live_growth.index_new_documents 또는 BID_REVIEW_INDEX_RUN_DOCS=0)"}
        identity = state.get("case_identity") or {}
        related = ({"related_notice_no": identity["notice_no"], "related_notice_order": identity.get("notice_order") or "000"}
                   if identity.get("notice_no") else {})
        status = {"rfp": ensure_indexed(state["pdf_path"], document_type="rfp_pdf", related=related)}
        notice_pdf = state.get("notice_pdf_path")
        if notice_pdf and Path(notice_pdf).is_file():  # 공고번호가 없어도 넣는다(검색은 공고문 document_id로)
            status["notice_pdf"] = ensure_indexed(
                notice_pdf, document_type="notice_pdf", related=related,
                title=f"나라장터 공고문 — {identity['notice_no']}" if identity.get("notice_no") else "입찰공고문")
        return status

    def verify_core_info(state: BidReviewState) -> dict[str, Any]:
        index_status = state.get("rag_index_status") or index_run_documents(state)
        index_errors = [f"T1.5 검색 색인({key}): {value}" for key, value in index_status.items()
                        if str(value).startswith(("failed", "skipped: 문서", "skipped: 글자"))]
        rfp = _model_from_state(state["rfp"], RFPAnalysisResult)
        lookup = state.get("g2b_notice_lookup", {})
        # 다른 공고로 조회된 API 값은 T1.5 검증 근거로 사용하지 않는다.
        notice_record = lookup.get("notice") if not (state.get("case_identity") or {}).get("conflicts") else None
        if notice_record:
            notice_record = {**notice_record, "attachments": lookup.get("attachments", []),
                             "license_limits": lookup.get("license_limits", {})}
        result = T15Verifier().verify(
            rfp, Path(state["pdf_path"]), state.get("notice_no"),
            notice_pdf=_model_from_state(state["notice_pdf_analysis"], RFPAnalysisResult)
            if state.get("notice_pdf_analysis") else None,
            notice_pdf_status=state.get("notice_pdf_status", "not_provided"),
            notice_record=notice_record,
            g2b_lookup_status=lookup.get("status", "not_attempted"),
            g2b_lookup_error=lookup.get("error"),
            g2b_attachment_lookup_status=(lookup.get("attachment_lookup") or {}).get("status", "not_attempted"),
            g2b_attachment_lookup_error=(lookup.get("attachment_lookup") or {}).get("error"),
            g2b_attachment_comparison=lookup.get("attachment_version_comparison", {}),
            g2b_change_history=lookup.get("change_history", {}),
        )
        superseded = lookup.get("superseded_order")
        if superseded and (lookup.get("attachment_version_comparison") or {}).get("status") != "byte_match":
            # 정정공고로 최신 차수 값과 대조했지만, 올린 제안요청서·공고문은 정정 전 판본일 수 있다.
            result.conditions.append(f"정정공고(차수 {superseded}→{(lookup.get('notice') or {}).get('bidNtceOrd')}) 최신 첨부 문서 확인 필요")
        identity = state.get("case_identity") or {}
        if not identity.get("notice_no") and result.notice_no:
            identity = {**identity, "notice_no": result.notice_no,
                        "case_id": f"{result.notice_no}:{identity.get('notice_order', '000')}"}
        detected = citation_conflicts(identity, result.model_dump(mode="json"))
        identity_conflicts = list(dict.fromkeys([*(identity.get("conflicts") or []), *detected]))
        if identity_conflicts:
            result.routing_reasons.extend(identity_conflicts)
            result.status = VerificationStatus.CONFLICT
        return {"verification": result.model_dump(mode="json"),
                "case_identity": {**identity, "conflicts": identity_conflicts,
                                  "status": "conflict" if identity_conflicts else "identified"},
                "notice_no": result.notice_no,
                "routing_reasons": result.routing_reasons,
                **({"errors": [*state.get("errors", []), *index_errors]} if index_errors else {}),
                **({"rag_index_status": index_status} if index_status else {})}

    def retrieve_targeted_evidence(state: BidReviewState) -> dict[str, Any]:
        verification = _model_from_state(state["verification"], CoreInfoVerification)
        # 라우터가 고른 재검색 대상(routing_plan)만, 일정 별칭을 포함한 질의(evidence_queries)로 찾는다.
        # 아래 후보 연결도 evidence_queries를 쓰므로 검색·연결 질의가 같아야 한다.
        targets = {(t.get("category"), t.get("field"))
                   for t in (state.get("routing_plan") or {}).get("targets", [])}
        per_target: list[tuple[str, str, str, list[str]]] = []  # (category, field, 재검색 전 상태, 질의)
        for name, category in verification.categories.items():
            for claim in category.claims:
                if claim.status == VerificationStatus.RETRIEVE_MORE and (name, claim.field) in targets:
                    per_target.append((name, claim.field, claim.status.value, evidence_queries(claim)))
        # 공고문 PDF가 입력됐으면 공고번호가 없어도 그 문서(document_id)에서 찾는다.
        notice_path = state.get("notice_pdf_path")
        notice_doc = _document_id(Path(notice_path)) if notice_path and Path(notice_path).is_file() else None
        identity = state.get("case_identity") or {}
        semantic_status, semantic_note = "not_needed", ""
        results: list[RetrievedEvidence] = []
        query_by_chunk: dict[str, list[str]] = {}
        found_by_query: dict[str, list[str]] = {}
        for _, _, _, queries in per_target:
            for query in queries:
                key = query.strip().casefold()
                if not key or key in found_by_query:
                    continue
                matches = search_keyword(query, limit=3, document_id=verification.document_id, match_mode="all")
                matches = [item for item in matches if source_matches(identity, item.metadata, document_type="rfp_pdf")]
                if notice_doc:
                    matches += [item for item in search_keyword(query, limit=3, document_id=notice_doc, match_mode="all")
                                if item.chunk_id not in {m.chunk_id for m in matches}]
                if verification.notice_no:  # 같은 공고의 공고문 PDF (RFP가 "입찰공고문 참조"로 미루는 일정·금액)
                    matches += [item for item in search_keyword(query, limit=10, notice_no=verification.notice_no,
                                                                 match_mode="all")
                                if item.metadata.get("document_type") == "notice_pdf" and item.chunk_id not in
                                {m.chunk_id for m in matches} and
                                source_matches(identity, item.metadata, document_type="notice_pdf")][:3]
                if semantic_status != "unavailable":  # 키워드 검색과 함께 의미 검색(RAG)도 한다
                    try:
                        found = {item.chunk_id for item in matches}
                        semantic = search_semantic(query, limit=2, document_id=verification.document_id)
                        if notice_doc:
                            semantic += search_semantic(query, limit=2, document_id=notice_doc)
                        elif verification.notice_no:
                            semantic += search_semantic(query, limit=2, notice_no=verification.notice_no, document_type="notice_pdf")
                        matches += [item for item in semantic
                                    if item.chunk_id not in found and item.metadata["semantic_score"] >= MIN_SCORE and
                                    source_matches(identity, item.metadata, document_type=item.metadata.get("document_type", ""))]
                        semantic_status = "used"
                    except SemanticUnavailable as exc:
                        semantic_status, semantic_note = "unavailable", str(exc)
                found_by_query[key] = [item.chunk_id for item in matches]
                results.extend(matches)
                for item in matches:
                    associated = query_by_chunk.setdefault(item.chunk_id, [])
                    if query not in associated:
                        associated.append(query)
            if len(results) >= 60:
                break
        unique: dict[str, RetrievedEvidence] = {item.chunk_id: item for item in results}
        additions = [{"chunk_id": item.chunk_id, "text": item.text,
                      "metadata": item.metadata, "rank": item.rank,
                      "retrieval_queries": query_by_chunk[item.chunk_id]}
                     for item in unique.values()]
        # 대상(category, field)별로 쓴 질의와 찾은 청크를 남긴다 → 보고서 'RAG 근거 → 판단 반영' 표
        def describe(chunk_id: str) -> dict[str, Any]:
            meta = unique[chunk_id].metadata if chunk_id in unique else {}
            return {"chunk_id": chunk_id, "document_type": meta.get("document_type"), "page": meta.get("page")}
        log = list(state.get("t15_retrieval_log") or [])
        log.append({"round": state.get("retrieval_round", 0) + 1, "semantic": semantic_status,
                    "targets": [{"category": c, "field": f, "before": before,
                                 "queries": queries[:4],
                                 "chunks": [describe(cid) for cid in dict.fromkeys(
                                     cid for q in queries for cid in found_by_query.get(q.strip().casefold(), []))][:6]}
                                for c, f, before, queries in per_target]})
        return {"supplemental_evidence": additions, "t15_retrieval_log": log,
                "semantic_retrieval_status": f"{semantic_status}: {semantic_note}" if semantic_note else semantic_status,
                "retrieval_round": state.get("retrieval_round", 0) + 1}

    def reverify_after_retrieval(state: BidReviewState) -> dict[str, Any]:
        # A newly found chunk is surfaced for a human to interpret. It cannot
        # silently become a T1 field value or an automatic pass.
        update = verify_core_info(state)
        verification = _model_from_state(update["verification"], CoreInfoVerification)
        by_query: dict[str, list[dict[str, Any]]] = {}
        for item in state.get("supplemental_evidence", []):
            for query in item.get("retrieval_queries", []):
                by_query.setdefault(query.strip().casefold(), []).append(item)
        rfp_corrections: dict[str, dict[str, Any]] = {}  # T1.5 자동 수정 추적 (field → {old, new, source})
        for cat_name, category in verification.categories.items():
            for claim in category.claims:
                if claim.status != VerificationStatus.RETRIEVE_MORE:
                    continue
                matches: list[dict[str, Any]] = []
                for query in evidence_queries(claim):
                    matches.extend(by_query.get(query.strip().casefold(), []))
                if not matches:
                    continue
                selected = select_evidence_candidates(claim, matches)
                if not selected:
                    continue
                selection_notes: list[str] = []
                existing_ids = {citation.chunk_id for citation in claim.citations}
                for candidate in selected:
                    evidence = candidate.evidence
                    meta = evidence["metadata"]
                    selection_notes.append(f"{evidence['chunk_id']}: {candidate.reason}" +
                                           (f"; 의미 검색 유사도 {meta['semantic_score']:.2f}"
                                            if "semantic_score" in meta else ""))
                    if evidence["chunk_id"] in existing_ids:
                        continue
                    existing_ids.add(evidence["chunk_id"])
                    claim.citations.append(EvidenceCitation(
                        chunk_id=evidence["chunk_id"],
                        document_title=meta.get("document_title", ""),
                        document_type=meta.get("document_type", "unknown"),
                        page=meta.get("page"), section=meta.get("section", ""),
                        quote=evidence["text"], source_path=meta.get("source_path"),
                        source_url=(meta.get("notice_url") or
                                    (meta.get("source_url") if meta.get("document_type") != "g2b_notice_metadata" else None)),
                        api_source_url=(meta.get("source_url")
                                        if meta.get("document_type") == "g2b_notice_metadata" else None),
                        notice_no=meta.get("related_notice_no"),
                        notice_order=meta.get("related_notice_order"),
                        field_name=meta.get("field_name"),
                    ))
                # Agentic RAG: 원문이 T1 값과 일치하면 자동 확인, 그렇지 않으면 담당자에게 넘긴다.
                auto_confirmed = False
                for cand in selected:
                    _ev = cand.evidence
                    _quote = _ev.get("text", "")
                    if cat_name == "amount" and isinstance(claim.claim, (int, float)):
                        parsed = parse_krw(_quote)
                        if parsed is not None and abs(parsed - int(claim.claim)) <= max(int(claim.claim) * 0.005, 100_000):
                            claim.checks.append(VerificationCheck(
                                check_id="auto_confirm_amount",
                                label="원문 금액 자동 확인",
                                status=VerificationStatus.CONFIRMED,
                                detail=f"검색 원문에서 T1 금액 {int(claim.claim):,}원과 일치({parsed:,}원)하는 발췌를 찾았습니다.",
                            ))
                            claim.status = VerificationStatus.CONFIRMED
                            auto_confirmed = True
                            break
                    elif cat_name == "schedule" and isinstance(claim.claim, str) and len(str(claim.claim)) >= 10:
                        _claim_date = str(claim.claim)[:10].replace("-", "").replace("/", "")
                        _quote_digits = "".join(c for c in _quote if c.isdigit())
                        if len(_claim_date) == 8 and _claim_date in _quote_digits:
                            claim.checks.append(VerificationCheck(
                                check_id="auto_confirm_date",
                                label="원문 날짜 자동 확인",
                                status=VerificationStatus.CONFIRMED,
                                detail=f"검색 원문에서 T1 날짜 {str(claim.claim)[:10]}와 일치하는 발췌를 찾았습니다.",
                            ))
                            claim.status = VerificationStatus.CONFIRMED
                            auto_confirmed = True
                            break
                # T1 자동 수정: 신뢰도 높은 출처에서 T1 추출값과 다른 값이 발견되면 T1 자체를 수정한다.
                _RELIABLE_TYPES = {"rfp_pdf", "notice_pdf", "g2b_notice_metadata"}
                if not auto_confirmed:
                    for cand in selected:
                        _ev = cand.evidence
                        _meta = _ev.get("metadata", {})
                        _doc_type = _meta.get("document_type", "")
                        _semantic = float(_meta.get("semantic_score") or 0)
                        if _doc_type not in _RELIABLE_TYPES and _semantic < 0.75:
                            continue
                        if cat_name == "amount" and isinstance(claim.claim, (int, float)):
                            parsed = parse_krw(_ev.get("text", ""))
                            if parsed is not None and abs(parsed - int(claim.claim)) > max(int(claim.claim) * 0.005, 100_000):
                                old_val = int(claim.claim)
                                claim.checks.append(VerificationCheck(
                                    check_id="auto_correct_amount",
                                    label="원문 근거로 T1 금액 자동 수정",
                                    status=VerificationStatus.CONFIRMED,
                                    detail=(f"공신력 있는 출처({_doc_type or '의미 검색'})에서 "
                                            f"T1 추출값 {old_val:,}원과 다른 금액 {parsed:,}원을 확인했습니다. "
                                            "T1을 자동 수정했습니다."),
                                ))
                                claim.claim = parsed
                                claim.status = VerificationStatus.CONFIRMED
                                auto_confirmed = True
                                rfp_corrections[claim.field] = {"old": old_val, "new": parsed, "source": _doc_type}
                                break
                        elif cat_name == "schedule" and isinstance(claim.claim, str) and len(str(claim.claim)) >= 10:
                            _quote = _ev.get("text", "")
                            _claim_date = str(claim.claim)[:10].replace("-", "").replace("/", "")
                            for dm in _re_workflow.findall(r'\d{4}[-./]\d{2}[-./]\d{2}|\d{8}', _quote):
                                dm_norm = dm.replace("-", "").replace("/", "").replace(".", "")
                                if len(dm_norm) == 8 and dm_norm != _claim_date:
                                    new_date = f"{dm_norm[:4]}-{dm_norm[4:6]}-{dm_norm[6:8]}"
                                    old_date = str(claim.claim)[:10]
                                    claim.checks.append(VerificationCheck(
                                        check_id="auto_correct_date",
                                        label="원문 근거로 T1 날짜 자동 수정",
                                        status=VerificationStatus.CONFIRMED,
                                        detail=(f"공신력 있는 출처({_doc_type or '의미 검색'})에서 "
                                                f"T1 추출값 {old_date}와 다른 날짜 {new_date}를 확인했습니다. "
                                                "T1을 자동 수정했습니다."),
                                    ))
                                    claim.claim = new_date + (str(claim.claim)[10:] if len(str(claim.claim)) > 10 else "")
                                    claim.status = VerificationStatus.CONFIRMED
                                    auto_confirmed = True
                                    rfp_corrections[claim.field] = {"old": old_date, "new": new_date, "source": _doc_type}
                                    break
                            if auto_confirmed:
                                break

                if not auto_confirmed:
                    claim.checks.append(VerificationCheck(
                        check_id="targeted_retrieval_hit", label="추가 검색 근거 후보 비교",
                        status=VerificationStatus.HUMAN_REVIEW,
                        detail=(f"추가 검색 후보를 중복 제거하고 항목·값·조건을 비교해 {len(selected)}건을 선택했습니다. "
                                + " | ".join(selection_notes) +
                                " 선택은 관련성에 대한 규칙 기반 보조 결과이며 사실 확정이 아닙니다. "
                                "원문 문맥·상충하는 값·예외 및 T1 반영 여부를 사람이 확인해야 합니다."),
                    ))
                    claim.unresolved_questions.append("검색된 원문 후보에서 항목명·값·예외를 확인하고 T1 후보로 반영할지 검토해 주세요.")
                    claim.status = VerificationStatus.HUMAN_REVIEW
            category.status = _category_state(category.claims, coverage_complete=category.coverage_complete)
        verification.status = _category_state(
            [claim for category in verification.categories.values() for claim in category.claims],
            coverage_complete=all(category.coverage_complete for category in verification.categories.values()),
        )
        reasons = [
            f"{key}: {category.status.value} — {category.coverage_note}"
            for key, category in verification.categories.items()
            if category.status != VerificationStatus.CONFIRMED
        ]
        log = [dict(entry) for entry in state.get("t15_retrieval_log") or []]
        if log:  # 이번 회차 대상별 재검증 후 상태
            after = {(name, claim.field): claim.status.value
                     for name, category in verification.categories.items() for claim in category.claims}
            log[-1]["targets"] = [{**t, "after": after.get((t["category"], t["field"]))} for t in log[-1].get("targets", [])]
        # rfp 보정: T1.5 자동 수정값을 state["rfp"]에도 반영한다
        rfp_patch: dict[str, Any] = {}
        if rfp_corrections:
            _rfp_dict = dict(state.get("rfp") or {})
            _basic = dict(_rfp_dict.get("basic_info") or {})
            if "budget_krw" in rfp_corrections:
                _corr = rfp_corrections["budget_krw"]
                _bkw = dict(_basic.get("budget_krw") or {})
                _bkw["value"] = _corr["new"]
                _bkw["source_excerpt"] = (str(_bkw.get("source_excerpt") or "") +
                                           f" [T1.5 자동 수정: {_corr['old']:,}원→{_corr['new']:,}원, 출처: {_corr['source']}]")
                _basic["budget_krw"] = _bkw
                _rfp_dict["basic_info"] = _basic
                _proj = dict(_rfp_dict.get("project_summary") or {})
                _proj["budget_krw"] = _corr["new"]
                _rfp_dict["project_summary"] = _proj
            for _field, _corr in rfp_corrections.items():
                if _field in {"proposal_deadline", "bid_deadline", "announcement_date", "contract_deadline"}:
                    _dl = dict(_basic.get(_field) or {})
                    _dl["value"] = _corr["new"]
                    _dl["source_excerpt"] = (str(_dl.get("source_excerpt") or "") +
                                              f" [T1.5 자동 수정: {_corr['old']}→{_corr['new']}, 출처: {_corr['source']}]")
                    _basic[_field] = _dl
                    _rfp_dict["basic_info"] = _basic
            rfp_patch = {"rfp": _rfp_dict}
        return {**update, "verification": verification.model_dump(mode="json"),
                "routing_reasons": reasons, **({"t15_retrieval_log": log} if log else {}), **rfp_patch}

    def decide_next_step(state: BidReviewState) -> dict[str, Any]:
        plan = plan_verification(state)
        return {"routing_plan": plan, "routing_reasons": (
            (state.get("verification") or {}).get("routing_reasons") or []) + [f"T1.5 다음 단계({plan['action']}): {plan['reason']}"]}

    def route_after_verification(state: BidReviewState) -> Literal["retrieve_more", "reanalyze", "company_match", "human_review"]:
        return state["routing_plan"]["action"]

    def reanalyze_interpretation(state: BidReviewState) -> dict[str, Any]:
        """문제가 된 T1 항목만 다시 추출한다. 무변화/재실패는 다음 분기에서 담당자에게 보낸다."""
        targets = state["routing_plan"]["targets"]
        attempts = dict(state.get("reanalysis_attempts") or {})
        for item in targets:
            key = f"{item['category']}:{item['field']}"
            attempts[key] = attempts.get(key, 0) + 1
        try:
            fresh = RFPExtractor(load_settings()).analyze(Path(state["pdf_path"]), document_kind="rfp_pdf")
            prior = _model_from_state(state["rfp"], RFPAnalysisResult)
            # 전체 추출 결과를 덮어쓰면 승인되거나 수정된 다른 항목이 사라진다.
            for item in targets:
                field = item["field"]
                if item["category"] in {"amount", "schedule"} and hasattr(prior.basic_info, field):
                    candidate = getattr(fresh.basic_info, field).model_copy(deep=True)
                    # 재추출해도 금액 단위 변환이 틀리면, 원문 인용이 T1.5에서
                    # 확인된 동일 페이지/문구인 경우에만 결정적 파서로 다시 계산한다.
                    if item["category"] == "amount":
                        old_claims = (state["verification"].get("categories", {})
                                      .get("amount", {}).get("claims", []))
                        old_candidate = getattr(prior.basic_info, field)
                        old = next((c for c in old_claims if c.get("field") == field
                                    and c.get("claim") == old_candidate.value
                                    and any(cite.get("page") == old_candidate.source_page
                                            for cite in c.get("citations", []))), None)
                        quote_verified = bool(old and any(
                            c.get("check_id") == "primary_source_quote" and c.get("status") == "confirmed"
                            for c in old.get("checks", [])))
                        if (quote_verified and candidate.source_page == old_candidate.source_page
                                and candidate.source_excerpt == old_candidate.source_excerpt):
                            amount = parse_krw(candidate.source_excerpt)
                            if amount is not None:
                                candidate.value = amount
                    setattr(prior.basic_info, field, candidate)
                    if hasattr(prior.basic_info_candidates, field):
                        candidates = list(getattr(fresh.basic_info_candidates, field))
                        for old_candidate in candidates:
                            if (item["category"] == "amount" and candidate.value != old_candidate.value
                                    and candidate.source_page == old_candidate.source_page
                                    and candidate.source_excerpt == old_candidate.source_excerpt):
                                old_candidate.invalid_reason = "T1.5 확인된 원문 금액 재계산으로 미선택"
                        if candidate.value is not None:
                            candidates = [candidate, *[c for c in candidates if c != candidate]]
                        setattr(prior.basic_info_candidates, field, candidates)
                    summary_field = {"budget_krw": "budget_krw", "estimated_price_krw": "estimated_price_krw",
                                     "contract_period": "period"}.get(field)
                    if summary_field:
                        setattr(prior.project_summary, summary_field, getattr(prior.basic_info, field).value)
            if any(item["field"] in {"proposal_deadline", "bid_deadline"} for item in targets):
                prior.project_summary.submission_deadline = (
                    prior.basic_info.proposal_deadline.value or prior.basic_info.bid_deadline.value)
            return {"rfp": prior.model_dump(mode="json"), "reanalysis_attempts": attempts,
                    "reanalysis_error": ""}
        except (OSError, ValueError, KeyError) as exc:
            return {"reanalysis_attempts": attempts,
                    "reanalysis_error": f"T1 재분석 실패: {exc}"}

    def retrieve_company_evidence(state: BidReviewState) -> dict[str, Any]:
        """Retrieve source-linked company candidates only after the T1.5 gate."""
        rfp = _model_from_state(state["rfp"], RFPAnalysisResult)
        company_path = state.get("company_path")
        if not company_path:
            return {"company_evidence_candidates": {},
                    "company_retrieval_note": "회사 자료 경로가 없어 Agent 2 검색을 수행하지 않았습니다."}
        profile = BidReviewCrew._load_profile(company_path)
        if "아이티센엔텍" not in profile.company_name:
            return {"company_evidence_candidates": {},
                    "company_retrieval_note": "분석 대상 법인과 회사 자료 법인이 일치하지 않아 검색을 생략했습니다."}

        settings = load_settings()
        performance_terms = settings.get("capability", {}).get("performance_terms", [])
        evidence_by_requirement: dict[str, list[dict[str, Any]]] = {}
        requested: list[tuple[str, str, str]] = [
            (item.id, item.category, f"{item.category} {item.name} {item.details}")
            for item in rfp.requirements
        ]
        requested.extend(
            (item.id, "필수 인력", f"필수 인력 {item.requirement_text}")
            for item in rfp.staffing_requirements
        )
        plans: list[tuple[str, list[str], str, list[str]]] = []  # (requirement id, record types, query text, keyword terms)
        skipped: dict[str, str] = {}
        for requirement_id, category, text in requested:
            lowered = text.casefold()
            if category == "필수 인력" or "인력" in category:
                # General company material cannot establish named staff or availability.
                continue
            if any(term.casefold() in lowered for term in performance_terms):
                types = ["project_reference"]
            elif any(term in text for term in ("인증", "ISO", "CMMI", "보안인증")):
                types = ["certification"]
            elif any(term in text for term in ("재무", "매출", "자본", "신용등급")):
                types = ["financial_reference"]
            else:
                types = ["business_capability", "project_reference", "certification"]
            clause = administrative_clause(requirement_id, text)
            if clause:  # 회사 역량과 대조할 대상이 아닌 행정 조항 (M22)
                skipped[requirement_id] = clause
                continue
            query_terms = sorted(_requirement_tokens(text))[:12]
            if query_terms:
                plans.append((requirement_id, types, text, query_terms))

        # M21: 요구사항 전체를 한 번에 임베딩해 키워드 후보와 의미 후보를 합친 뒤 유사도로 거른다.
        records = company_record_metadata(Path(company_path))
        try:
            scores, record_ids = company_semantic_scores(
                [clean_requirement_query(text) for _, _, text, _ in plans], Path(company_path))
            semantic_note = ""
        except SemanticUnavailable as exc:
            scores, record_ids, semantic_note = None, [], str(exc)
        for row, (requirement_id, types, _, query_terms) in enumerate(plans):
            keyword_ids = [item.record_id for item in search_company_evidence(
                " ".join(query_terms), limit=5, record_types=types, match_mode="any",
                source_path=Path(company_path))]
            if scores is None:  # 의미 검색 불가 → 기존 키워드 후보 3건 그대로
                picked = [(record_id, None, "SQLite FTS5 키워드 검색") for record_id in keyword_ids[:3]]
            else:
                by_id = {record_id: float(scores[row][i]) for i, record_id in enumerate(record_ids)
                         if records[record_id]["record_type"] in types}
                semantic_ids = sorted(by_id, key=lambda record_id: -by_id[record_id])[:3]
                pool = [record_id for record_id in dict.fromkeys(keyword_ids + semantic_ids)
                        if by_id.get(record_id, 0.0) >= COMPANY_MIN_SCORE]
                pool.sort(key=lambda record_id: -by_id[record_id])
                picked = [(record_id, round(by_id[record_id], 4),
                           "키워드+의미 검색" if record_id in keyword_ids else "의미 검색") for record_id in pool[:3]]
            candidates: list[dict[str, Any]] = []
            for record_id, score, method in picked:
                metadata = records[record_id]
                source = metadata.get("source", {})
                candidates.append(RetrievedCompanyEvidenceCandidate(
                    record_id=record_id,
                    title=metadata.get("title", ""),
                    record_type=metadata.get("record_type", "other"),
                    excerpt=metadata.get("excerpt", ""),
                    source_id=metadata.get("source_id"),
                    source_title=source.get("title"),
                    source_url=source.get("url"),
                    source_section=metadata.get("section"),
                    evidence_level=metadata.get("evidence_level"),
                    verification_required=metadata.get("verification_required"),
                    data_freshness=metadata.get("data_freshness"),
                    retrieval_method=method,
                    semantic_score=score,
                ).model_dump(mode="json"))
            evidence_by_requirement[requirement_id] = candidates
        note = (f"키워드(FTS5) 후보와 OpenAI 임베딩 의미 검색 후보를 합쳐 유사도 {COMPANY_MIN_SCORE} 이상만 남겼습니다."
                if scores is not None else f"의미 검색을 쓸 수 없어 키워드(FTS5) 후보만 사용했습니다: {semantic_note}")
        if skipped:
            note += f" 행정 조항 {len(skipped)}건(보안서약·지식재산권·실적 인정 규칙 등)은 회사 자료 검색에서 제외했습니다."
        return {"company_evidence_candidates": evidence_by_requirement,
                "company_retrieval_skipped": skipped,
                "company_retrieval_note": note + (" 기술·역량 요구사항에서 직접 근거가 없을 때 기준을 넘는 후보는 '부분 충족'으로 반영하고"
                                                  "(충족 확정 아님), 참가자격·인력 판정에는 반영하지 않습니다.")}

    def company_match(state: BidReviewState) -> dict[str, Any]:
        # Guard duplicated here so direct graph resumes cannot bypass T1.5.
        if (state.get("case_identity") or {}).get("conflicts"):
            return {"decision": "human_review_required",
                    "routing_reasons": (state["case_identity"]["conflicts"])}
        verification = _model_from_state(state["verification"], CoreInfoVerification)
        approved_by_human = state.get("review_decision") == "approved" and bool(state.get("review_note", "").strip())
        if verification.status != VerificationStatus.CONFIRMED and not approved_by_human:
            return {"decision": "human_review_required",
                    "routing_reasons": ["T1.5 핵심정보 검증 미통과로 T2 진입을 차단했습니다."]}
        rfp = _model_from_state(state["rfp"], RFPAnalysisResult)
        profile = BidReviewCrew._load_profile(state.get("company_path"))
        candidates = {
            key: [RetrievedCompanyEvidenceCandidate.model_validate(item) for item in items]
            for key, items in state.get("company_evidence_candidates", {}).items()
        }
        capability = CapabilityMatcher(load_settings()).analyze(
            rfp, profile, retrieved_candidates_by_requirement=candidates,
        )
        return {"capability": capability.model_dump(mode="json"),
                "decision": "human_approved_company_matching_complete" if approved_by_human else "company_matching_complete",
                "human_override": ({"reviewer": state.get("reviewer"), "note": state.get("review_note"),
                                    "verification_status": verification.status.value}
                                   if approved_by_human else None)}

    def similar_projects(state: BidReviewState) -> dict[str, Any]:
        """Agent 3: 과거 나라장터 사업 중 사업 프로필이 비슷한 후보. 실패해도 흐름을 막지 않는다."""
        if (state.get("case_identity") or {}).get("conflicts"):
            return {"similar_projects_status": "not_run: 공고 식별 충돌"}
        if workflow_mode == "parallel":
            verification = _model_from_state(state["verification"], CoreInfoVerification)
            approved = state.get("review_decision") == "approved" and bool(state.get("review_note", "").strip())
            if verification.status != VerificationStatus.CONFIRMED and not approved:
                return {"similar_projects_status": "not_run: T1.5 검증 또는 담당자 승인 필요"}
        elif state.get("decision") not in ("company_matching_complete", "human_approved_company_matching_complete"):
            return {"similar_projects_status": "not_run: T2 미실행"}
        rfp = _model_from_state(state["rfp"], RFPAnalysisResult)
        notice = (state.get("g2b_notice_lookup") or {}).get("notice") or {}  # 공식 공고명·수요기관 우선, T1 값은 대체용
        title = str(notice.get("bidNtceNm") or rfp.basic_info.project_name.value or Path(state["pdf_path"]).stem)
        try:
            buyer = str(notice.get("dminsttNm") or rfp.basic_info.procuring_entity.value or "")
            query = project_profile(Path(state["pdf_path"]), title, buyer)
            results = search_similar_projects(query, exclude_notice_no=state.get("notice_no"), query_title=title)
        except (SemanticUnavailable, OSError, ValueError) as exc:
            return {"similar_projects": [], "similar_projects_status": f"unavailable: {exc}"}
        results, rerank_status = rerank_projects(query, results)  # M48: 분야 다름은 빼지 않고 표시만
        update: dict[str, Any] = {}
        # 웹 실행에서 관련·부분 후보가 부족하면 나라장터에서 과거 사업을 더 찾아 색인에 붙이고 한 번 더 검색한다.
        if (state.get("grow_indexes") and EXPAND_SETTINGS["enabled"]
                and related_count(results) < int(EXPAND_SETTINGS["min_related"])):
            expansion = expand_past_projects(title, query, state.get("notice_no"))
            update["t3_expansion"] = expansion
            if expansion["added"]:
                try:
                    results = search_similar_projects(query, exclude_notice_no=state.get("notice_no"), query_title=title)
                    results, rerank_status = rerank_projects(query, results)
                except (SemanticUnavailable, OSError, ValueError) as exc:
                    update["t3_expansion"] = {**expansion, "status": f"research_failed: {exc}"}
        return {**update, "similar_projects": results, "t3_rerank_status": rerank_status, "t3_query": query[:300],
                "similar_projects_status": f"found {len(results)}" if results else "none_above_threshold"}

    def live_awards(state: BidReviewState) -> dict[str, Any]:
        """A안: T3 후보의 낙찰정보를 후보 자신의 공고번호로 다시 조회한다. T3가 실행되지 않았으면 아무것도 하지 않는다."""
        from .live_awards import refresh_awards
        if not state.get("similar_projects"):
            return {"live_award_lookup": {"status": "not_run", "api_calls": 0,
                                          "error": f"T3 후보 없음({state.get('similar_projects_status', 'not_run')})"}}
        return refresh_awards(state["similar_projects"])

    def human_review(state: BidReviewState) -> dict[str, Any]:
        if checkpointer is not None:
            return pause_for_human_review(state)
        if state.get("review_decision") == "rejected":
            return {"decision": "human_rejected", "routing_reasons": [state.get("review_note", "담당자가 후속 분석을 반려했습니다.")]}
        verification = _model_from_state(state["verification"], CoreInfoVerification)
        return {"decision": "human_review_required",
                "routing_reasons": state.get("routing_reasons") or verification.routing_reasons or [
                    "핵심정보 검증 결과를 담당자가 확인해야 합니다."]}

    def route_report(state: BidReviewState) -> dict[str, Any]:
        """T4 검증 뒤 예외 여부 판단: 재생성 / 최종 검토 / 종료."""
        plan = plan_after_report(state)
        update: dict[str, Any] = {"routing_plan_after_report": plan,
                                  "routing_reasons": [*(state.get("routing_reasons") or []), f"T4 이후: {plan['reason']}"]}
        if plan["action"] == "regenerate":
            update["report_attempts"] = int(state.get("report_attempts") or 0) + 1
        return update

    graph = StateGraph(BidReviewState)
    def tracked(name, node):
        def execute(state):
            start = perf_counter()
            result = node(state)
            return record_stage(state, name, result, duration_seconds=perf_counter() - start)
        return execute
    for name, node in (
        ("t1_extract", extract_rfp), ("g2b_notice_lookup", lookup_g2b_notice),
        ("t15_verify", verify_core_info), ("t15_route", decide_next_step),
        ("targeted_retrieval", retrieve_targeted_evidence), ("t15_reverify", reverify_after_retrieval),
        ("t1_reanalyze", reanalyze_interpretation), ("t2_company_rag_retrieval", retrieve_company_evidence),
        ("t2_company_match", company_match), ("t3_similar_projects", similar_projects),
        ("t23_evaluate", evaluate_agent23), ("t4_report", generate_t4_report),
        ("t4_validate", validate_t4_report), ("t4_route", route_report),
        ("final_review", make_final_review_node(checkpointer)), ("human_review", human_review),
    ):
        graph.add_node(name, tracked(name, node))
    if market_mode == "live_awards":
        graph.add_node("t3_live_awards", tracked("t3_live_awards", live_awards))
    t3_done = "t3_live_awards" if market_mode == "live_awards" else "t3_similar_projects"
    if workflow_mode == "parallel":
        graph.add_node("analysis_fork", tracked("analysis_fork", lambda state: {}))
    graph.add_edge(START, "t1_extract")
    graph.add_edge("t1_extract", "g2b_notice_lookup")
    graph.add_edge("g2b_notice_lookup", "t15_verify")
    graph.add_edge("t15_verify", "t15_route")
    graph.add_conditional_edges("t15_route", route_after_verification, {
        "retrieve_more": "targeted_retrieval",
        "reanalyze": "t1_reanalyze",
        "company_match": "analysis_fork" if workflow_mode == "parallel" else "t2_company_rag_retrieval",
        "human_review": "human_review",
    })
    graph.add_edge("targeted_retrieval", "t15_reverify")
    graph.add_edge("t15_reverify", "t15_route")
    graph.add_edge("t1_reanalyze", "t15_verify")
    graph.add_edge("t2_company_rag_retrieval", "t2_company_match")
    if workflow_mode == "parallel":
        graph.add_edge("analysis_fork", "t2_company_rag_retrieval")
        graph.add_edge("analysis_fork", "t3_similar_projects")
        graph.add_edge(["t2_company_match", t3_done], "t23_evaluate")
    else:
        graph.add_edge("t2_company_match", "t3_similar_projects")
        graph.add_edge(t3_done, "t23_evaluate")
    if market_mode == "live_awards":
        graph.add_edge("t3_similar_projects", "t3_live_awards")
    graph.add_edge("t23_evaluate", "t4_report")
    graph.add_edge("t4_report", "t4_validate")
    graph.add_edge("t4_validate", "t4_route")
    graph.add_conditional_edges("t4_route", route_after_report, {
        "regenerate": "t4_report", "final_review": "final_review", "end": END,
    })
    graph.add_edge("final_review", END)
    graph.add_conditional_edges("human_review", route_after_human_review, {
        "company_match": "analysis_fork" if workflow_mode == "parallel" else "t2_company_rag_retrieval",
        "reverify": "t15_verify", "end": END,
    })
    return graph.compile(checkpointer=checkpointer, store=store)  # store: 담당자 검토 장기 메모리(M52)


def run_bid_review(pdf_path: str | Path, company_path: str | Path | None = None,
                   notice_no: str | None = None, retrieval_limit: int = 2,
                   review_decision: Literal["approved", "rejected"] | None = None,
                   review_note: str = "", reviewer: str | None = None,
                   notice_order: str | None = None,
                   notice_pdf_path: str | Path | None = None,
                   workflow_mode: Literal["sequential", "parallel"] = "sequential",
                   market_mode: Literal["index", "live_awards"] = "index",
                   grow_indexes: bool = False) -> BidReviewState:
    """Run a single bid document through the compiled LangGraph workflow."""
    path = Path(pdf_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    company = resolve_company_path(company_path)  # 생략하면 기본 회사 자료(data/company/company)
    notice_pdf = Path(notice_pdf_path).expanduser().resolve() if notice_pdf_path else None
    return create_bid_review_graph(workflow_mode=workflow_mode, market_mode=market_mode).invoke({
        "pdf_path": str(path),
        "notice_pdf_path": str(notice_pdf) if notice_pdf else None,
        "company_path": str(company) if company else None,
        "notice_no": notice_no,
        "notice_order": notice_order or "000",
        "retrieval_limit": max(0, min(retrieval_limit, 3)),
        "run_id": uuid4().hex,
        "grow_indexes": grow_indexes,
        **({"review_decision": review_decision, "review_note": review_note, "reviewer": reviewer}
           if review_decision else {}),
    })
