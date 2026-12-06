"""CrewAI 실행에도 LangGraph와 같은 나라장터 공고 조회·T3 유사 사업 결과를 만든다.

LangGraph는 T1.5(공고 조회)와 T3(유사 사업)를 State에 남기고 체크리스트가 그것을 쓴다. CrewAI 실행에는 그 단계가 없어
K2·K3·S1~S5가 자주 미정이 되므로, 실행이 끝난 뒤 같은 함수로 계산해 검토 폴더의 g2b_context.json에 저장한다.
체크리스트(web/runs._checklist)는 LangGraph 결과가 없을 때 이 파일을 쓴다. 실패해도 검토를 막지 않는다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import RFPAnalysisResult

CONTEXT_FILE = "g2b_context.json"
ENV = "BID_REVIEW_G2B_CONTEXT"  # "0"이면 끈다(테스트·오프라인 재현용)


def enabled() -> bool:
    return os.environ.get(ENV, "1") != "0"


def _notice_lookup(notice_no: str | None, order: str) -> dict[str, Any]:
    if not notice_no:
        return {"status": "not_requested", "error": "공고번호가 없어 나라장터 조회를 하지 않았습니다."}
    from .web.notices import NoticeError, fetch_notice_by_number  # noqa: PLC0415
    try:
        lookup = fetch_notice_by_number(notice_no, order)
    except NoticeError as exc:
        return {"status": "unavailable", "error": str(exc)}
    return {"status": "found", **lookup} if lookup else {"status": "not_found", "error": "일치하는 나라장터 공고 없음"}


def _similar(pdf_path: Path, rfp: RFPAnalysisResult, notice: dict, notice_no: str | None) -> tuple[list[dict], str]:
    try:
        from .rag.t3_rerank import rerank_projects  # noqa: PLC0415
        from .rag.past_projects import project_profile, search_similar_projects  # noqa: PLC0415
        title = str(notice.get("bidNtceNm") or rfp.basic_info.project_name.value or pdf_path.stem)
        buyer = str(notice.get("dminsttNm") or rfp.basic_info.procuring_entity.value or "")
        query = project_profile(pdf_path, title, buyer)
        results = search_similar_projects(query, exclude_notice_no=notice_no, query_title=title)
        results, _ = rerank_projects(query, results)
    except Exception as exc:  # noqa: BLE001 — 색인·임베딩이 없으면 유사 사업 없이 진행
        return [], f"unavailable: {type(exc).__name__}: {exc}"
    return results, f"found {len(results)}" if results else "none_above_threshold"


def build_context(pdf_path: str | Path, rfp: RFPAnalysisResult, notice_no: str | None = None, order: str = "000") -> dict[str, Any]:
    notice_no = notice_no or (str(rfp.basic_info.notice_number.value) if rfp.basic_info.notice_number.value else None)
    lookup = _notice_lookup(notice_no, order)
    projects, status = _similar(Path(pdf_path), rfp, lookup.get("notice") or {}, notice_no)
    return {"source": "crewai", "created_at": datetime.now().isoformat(timespec="seconds"), "notice_no": notice_no,
            "g2b_notice_lookup": lookup, "similar_projects": projects, "similar_projects_status": status}


def write_context(output_dir: str | Path, pdf_path: str | Path, rfp: RFPAnalysisResult, notice: dict | None = None) -> Path | None:
    if not enabled():
        return None
    notice = notice or {}
    context = build_context(pdf_path, rfp, notice.get("bidNtceNo") or notice.get("notice_no"),
                            str(notice.get("bidNtceOrd") or notice.get("notice_order") or "000"))
    path = Path(output_dir) / CONTEXT_FILE
    path.write_text(json.dumps(context, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path
