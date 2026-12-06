"""'RAG 검색 근거 → 판단 반영' 표: 어떤 질의로 무엇을 찾았고, 어느 항목의 판단에 어떻게 쓰였는지.

T1.5 추가 검색(공고 문서 청크) · T2 회사 RAG(회사 자료 record) · T3 유사 사업(과거 공고)을 한 표로 모은다.
보고서(report_details.rag_usage, 마크다운)와 웹 요약 화면이 같은 행을 쓴다.
"""
from __future__ import annotations

from typing import Any

STATUS_KO = {"confirmed": "확인 완료", "retrieve_more": "근거 부족", "human_review": "근거 찾음·담당자 확인", "conflict": "충돌"}


def _claim_status(state: dict[str, Any], category: str, field: str) -> str | None:
    for claim in ((state.get("verification") or {}).get("categories") or {}).get(category, {}).get("claims", []):
        if claim.get("field") == field:
            return claim.get("status")
    return None


def _short(text: str, limit: int = 60) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def build_rag_usage(state: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    # 1) T1.5 추가 검색: 근거가 부족한 핵심정보(금액·일정·자격)를 공고 문서 색인에서 다시 찾아 재검증에 넣는다.
    #    대상(category, field)마다 그 대상에 쓴 질의·찾은 청크·재검색 전후 상태를 따로 적는다.
    for entry in state.get("t15_retrieval_log") or []:
        for target in entry.get("targets", []):
            chunks = target.get("chunks") or []
            found = ", ".join(f"{c.get('document_type') or '문서'} p.{c.get('page') or '?'}" for c in chunks[:4])
            before, after = target.get("before"), target.get("after")
            if after is None:
                after = _claim_status(state, target["category"], target["field"])
            if not chunks:
                effect = f"찾은 근거 없음 · {STATUS_KO.get(after, after)}로 남음"
            elif before != after:
                effect = f"재검증 근거로 사용 · {STATUS_KO.get(before, before)} → {STATUS_KO.get(after, after)}"
            else:
                effect = f"재검증 근거로 사용 · 상태 그대로({STATUS_KO.get(after, after)})"
            rows.append({"stage": f"T1.5 추가 검색 {entry.get('round')}회차",
                         "query": _short(" / ".join((target.get("queries") or [])[:2])),
                         "found": found or "찾은 청크 없음",
                         "used_for": f"{target['category']}:{target['field']}",
                         "effect": effect})
    # 2) T2 회사 RAG: 요구사항별 회사 자료 검색 후보 → 상태 변경(부분 충족) 또는 담당자 확인 후보
    capability = state.get("capability") or {}
    candidates = state.get("company_evidence_candidates") or {}
    matches = {m["requirement_id"]: m for key in ("requirement_matches", "staffing_matches", "eligibility_matches")
               for m in capability.get(key, [])}
    requirement_text = {r.get("id"): r.get("name") for r in (state.get("rfp") or {}).get("requirements", [])}
    for requirement_id, items in candidates.items():
        if not items:
            continue
        match = matches.get(requirement_id) or {}
        found = ", ".join(f"{c['record_id']}" + (f"({c['semantic_score']:.2f})" if c.get("semantic_score") is not None else "")
                          for c in items[:3])
        rows.append({"stage": "T2 회사 RAG", "query": _short(requirement_text.get(requirement_id) or requirement_id),
                     "found": found, "used_for": requirement_id,
                     "effect": (match.get("rag_effect") or "담당자 확인 후보(상태 변경 없음)")
                     + (f" · 적합도 점수 반영 {match.get('score')}" if match.get("rag_effect", "").startswith("확인 필요 →") else "")})
    # 3) T3 유사 사업: 과거 나라장터 공고 → 체크리스트 S5(경쟁 강도)·보고서 시장 항목
    for project in (state.get("similar_projects") or [])[:5]:
        rows.append({"stage": "T3 유사 사업", "query": _short(state.get("t3_query") or "사업 프로필(개요·목적·범위)"),
                     "found": f"{project.get('notice_id')} {_short(project.get('title'), 30)} (유사도 {float(project.get('similarity') or 0):.2f})",
                     "used_for": "체크리스트 S5 경쟁 강도·보고서 시장 항목",
                     "effect": "참여 업체 수로 경쟁 강도 추정(직전 차수 없을 때) · 판정은 바꾸지 않음"})
    return rows


def rag_usage_markdown(rows: list[dict[str, str]], limit: int = 40) -> list[str]:
    lines = ["## RAG 검색 근거 → 판단 반영", ""]
    if not rows:
        return lines + ["- 이번 실행에서는 판단에 쓴 검색 결과가 없습니다(추가 검색 불필요, 색인 없음 또는 후보 없음).", ""]
    lines += ["| 단계 | 검색 질의 | 찾은 문서·청크(record_id) | 쓰인 항목 | 판단에 준 영향 |", "|---|---|---|---|---|"]
    for row in rows[:limit]:
        lines.append("| " + " | ".join(str(row[k]).replace("|", "／") for k in ("stage", "query", "found", "used_for", "effect")) + " |")
    if len(rows) > limit:
        lines.append(f"\n- 외 {len(rows) - limit}건은 report_details.rag_usage에 있습니다.")
    return lines + [""]
