"""키 없이 CLI로 LT-01을 돌려도 이번 RFP·공고문이 T1.5 색인에 들어가 추가 검색이 근거를 찾고, 재검색 대상이 줄어든다."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LT01 = ROOT / "data/test_cases/LT-01"


@pytest.mark.skipif(importlib.util.find_spec("langgraph") is None or not (LT01 / "rfp.pdf").is_file(),
                    reason="LangGraph·LT-01 문서 필요")
def test_lt01_keyless_run_indexes_documents_and_finds_chunks(tmp_path, monkeypatch) -> None:
    for key in ("OPENAI_API_KEY", "G2B_SERVICE_KEY", "G2B_BID_NOTICE_KEY"):
        monkeypatch.delenv(key, raising=False)
    import bid_review.web.notices as notices
    monkeypatch.setattr(notices, "_key", lambda: "")  # .env에 키가 있어도 키 없는 실행으로
    monkeypatch.setenv("BID_REVIEW_RAG_DIR", str(tmp_path / "rag"))  # 빈 색인(새로 clone한 환경)에서 시작
    monkeypatch.setenv("BID_REVIEW_INDEX_RUN_DOCS", "1")
    from bid_review.rag.workflow import run_bid_review
    state = run_bid_review(LT01 / "rfp.pdf", notice_pdf_path=LT01 / "notice.pdf")
    status = state["rag_index_status"]
    assert status["rfp"].startswith("새 색인 생성, indexed") and status["notice_pdf"].startswith("indexed"), status
    log = state["t15_retrieval_log"]
    assert log, "targeted_retrieval이 실행되어야 함"
    chunks = [c for entry in log for t in entry["targets"] for c in t["chunks"]]
    assert chunks, "추가 검색에서 청크를 하나 이상 찾아야 함"
    assert any(c["document_type"] == "notice_pdf" for c in chunks), "공고번호 없이도 공고문 document_id로 검색"
    counts = [len(entry["targets"]) for entry in log]
    assert len(counts) >= 2 and counts[-1] < counts[0], f"재검색 대상 수가 줄어야 함: {counts}"
    nodes = [e["node"] for e in state["execution_history"]]
    assert nodes.index("targeted_retrieval") < nodes.index("t15_reverify")
