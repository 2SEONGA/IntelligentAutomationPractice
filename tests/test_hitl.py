"""실제 SQLite·interrupt·재개 테스트. PDF 추출·API는 고정 Node로 대체한다."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Any, TypedDict
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from langgraph.graph import START, END, StateGraph
from bid_review.models import RFPAnalysisResult, CapabilityMatchingResult
from bid_review.project_scale import review_project_scale
from bid_review.rag.hitl_review import pause_for_human_review, route_after_human_review
from bid_review.rag.hitl_runtime import start_review, review_status, resume_review, state_timeline, recall_memories
from bid_review.rag.report_nodes import generate_t4_report
from bid_review.rag.report_validation import validate_t4_report


class StubState(TypedDict, total=False):
    pdf_path: str
    notice_pdf_path: str | None
    company_path: str | None
    notice_no: str | None
    notice_order: str
    retrieval_limit: int
    run_id: str
    source_fingerprints: dict
    review_history: list
    rfp: dict
    verification: dict
    review_decision: str | None
    reviewer: str
    review_note: str
    decision: str
    routing_reasons: list
    human_override: dict | None
    capability: dict | None
    company_evidence_candidates: dict
    similar_projects: list
    similar_projects_status: str
    market: dict | None
    report: dict | None
    report_details: dict | None
    report_validation: dict
    t4_status: str
    errors: list


def _event(state, node):
    with Path(state["pdf_path"]).with_suffix(".events").open("a", encoding="utf-8") as handle:
        handle.write(node + "\n")


def build_test_graph(checkpointer, store=None):
    def t1(state):
        _event(state, "t1")
        rfp = RFPAnalysisResult().model_dump(mode="json")
        rfp["basic_info"]["procuring_entity"]["value"] = "테스트기관"  # 장기 메모리 namespace
        return {"rfp": rfp, "errors": []}

    def verify(state):
        _event(state, "t15")
        status = "confirmed" if state["rfp"]["basic_info"]["budget_krw"]["value"] == 123 else "human_review"
        return {"verification": {"status": status, "categories": {}}, "routing_reasons": ["테스트용 검토"]}

    def t2(state):
        _event(state, "t2")
        return {"capability": CapabilityMatchingResult(fit_score={"value": 0, "formula": "테스트용"}).model_dump(mode="json"),
                "decision": "company_matching_complete"}

    def t3(state):
        _event(state, "t3")
        return {"similar_projects": [], "similar_projects_status": "none_above_threshold"}

    graph = StateGraph(StubState)
    for name, node in (("t1", t1), ("t15", verify), ("human_review", pause_for_human_review),
                       ("t2", t2), ("t3", t3), ("t4", generate_t4_report), ("validate", validate_t4_report)):
        graph.add_node(name, node)
    graph.add_edge(START, "t1")
    graph.add_edge("t1", "t15")
    graph.add_conditional_edges("t15", lambda state: "t2" if state["verification"]["status"] == "confirmed" else "human_review")
    graph.add_conditional_edges("human_review", route_after_human_review,
                                {"company_match": "t2", "reverify": "t15", "end": END})
    graph.add_edge("t2", "t3")
    graph.add_edge("t3", "t4")
    graph.add_edge("t4", "validate")
    graph.add_edge("validate", END)
    return graph.compile(checkpointer=checkpointer, store=store)


class HITLTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.pdf = self.folder / "fixture.pdf"
        self.pdf.write_bytes(b"fixed-input-for-stub-nodes")
        self.db = self.folder / "checkpoints.sqlite3"

    def start(self, thread="case1"):
        return start_review(self.pdf, thread_id=thread, db_path=self.db, graph_factory=build_test_graph)

    def resume(self, result, action="approve", **kwargs):
        response = {"action": action, "reviewer": "테스트 담당자", "note": "고정 입력 연결 검토", "corrections": {}}
        response.update(kwargs)
        return resume_review(result["thread_id"], result["interrupts"][0]["id"], response,
                             db_path=self.db, graph_factory=build_test_graph)

    def edit(self, result, value=123):
        return self.resume(result, "edit", corrections={"budget_krw": {
            "value": value, "source_page": 1, "source_excerpt": "테스트 사업금액", "source_document": "rfp_pdf"}})

    def events(self):
        return self.pdf.with_suffix(".events").read_text().splitlines()

    def test_pause_saved_and_reopen_status(self):
        initial = self.start()
        reopened = review_status("case1", db_path=self.db, graph_factory=build_test_graph)
        self.assertEqual(initial["status"], "paused")
        self.assertEqual(initial["interrupts"], reopened["interrupts"])
        self.assertEqual(reopened["state"]["run_id"], "case1")

    def test_approve_resumes_without_repeating_t1(self):
        result = self.resume(self.start())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.events(), ["t1", "t15", "t2", "t3"])
        self.assertIn("report", result["state"])
        self.assertEqual(result["state"]["review_history"][0]["action"], "approve")

    def test_state_timeline_reads_checkpoints_in_order(self):
        self.resume(self.start())
        timeline = state_timeline("case1", db_path=self.db, graph_factory=build_test_graph)
        steps = [entry["completed"] for entry in timeline]
        self.assertEqual(steps[:3], [["입력"], ["t1"], ["t15"]])
        paused = [entry for entry in timeline if entry["paused"]]
        self.assertEqual(len(paused), 1)  # 담당자 검토 대기는 한 번
        after = timeline[timeline.index(paused[0]) + 1]
        self.assertEqual(after["completed"], ["담당자 검토"])
        self.assertIn("review_history", after["changed_keys"] + after["added_keys"])
        self.assertEqual(timeline[-1]["next"], [])
        with self.assertRaises(ValueError):
            state_timeline("none", db_path=self.db, graph_factory=build_test_graph)

    def test_review_memory_crosses_threads_by_buyer(self):
        """M52: 한 실행의 담당자 검토가 store에 남고, 같은 수요기관의 다른 실행에서 참고로 보인다."""
        first = self.start("mem1")
        self.assertEqual(first["interrupts"][0]["value"]["past_reviews"], [], "처음엔 기억 없음")
        self.resume(first, note="금액은 별첨 표 기준으로 확인")
        second = self.start("mem2")
        past = second["interrupts"][0]["value"]["past_reviews"]
        self.assertEqual(len(past), 1)
        self.assertEqual((past[0]["run_id"], past[0]["buyer"], past[0]["action"], past[0]["note"]),
                         ("mem1", "테스트기관", "approve", "금액은 별첨 표 기준으로 확인"))
        self.assertEqual(past[0]["issues"], ["테스트용 검토"])
        # 웹 화면용 조회: 같은 결과, 지금 실행(mem2) 메모는 빼고 보여준다
        self.resume(second, "reject", note="반려")
        self.assertEqual([m["run_id"] for m in recall_memories("테스트기관", exclude_run="mem2", db_path=self.db)], ["mem1"])
        self.assertEqual([m["action"] for m in recall_memories("테스트기관", db_path=self.db)], ["reject", "approve"])
        self.assertEqual(recall_memories("다른기관", db_path=self.db), [])
        # 수요기관을 모르면(offline 업로드) RFP에서 읽은 공고번호로 묶는다
        from bid_review.rag.review_memory import scope_of
        self.assertEqual(scope_of({"case_identity": {"notice_no": "R26BK01762350"}}),
                         ("notice:R26BK01762350", "같은 공고 · R26BK01762350"))
        self.assertIsNone(scope_of({}))
        # namespace에 쓸 수 없는 '.'이 든 기관명도 저장·조회된다. 저장 실패는 검토를 막지 않는다.
        from langgraph.store.memory import InMemoryStore
        from bid_review.rag import review_memory
        store, dotted = InMemoryStore(), {"rfp": {"basic_info": {"procuring_entity": {"value": "(주)A.B"}}}, "run_id": "x"}
        review_memory.remember(store, dotted, {"at": "t", "action": "approve", "note": "점", "changes": {}})
        self.assertEqual([m["note"] for m in review_memory.recall(store, "(주)A.B")], ["점"])
        class Broken:
            def put(self, *args): raise RuntimeError("db down")
            def search(self, *args, **kwargs): raise RuntimeError("db down")
        review_memory.remember(Broken(), dotted, {"at": "t", "action": "approve", "note": "", "changes": {}})
        self.assertEqual(review_memory.recall(Broken(), "(주)A.B"), [])
        # 기억은 참고용: 두 번째 실행의 판정 흐름은 그대로(반려 → T2 미실행)
        self.assertEqual(review_status("mem2", db_path=self.db, graph_factory=build_test_graph)["state"]["decision"], "human_rejected")

    def test_reject_does_not_run_t2_or_t4(self):
        result = self.resume(self.start(), "reject")
        self.assertEqual(result["state"]["decision"], "human_rejected")
        self.assertEqual(self.events(), ["t1", "t15"])
        self.assertFalse(result["state"].get("report"))

    def test_edit_reverifies_and_keeps_audit(self):
        result = self.edit(self.start())
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.events(), ["t1", "t15", "t15", "t2", "t3"])
        state = result["state"]
        self.assertEqual(state["rfp"]["project_summary"]["budget_krw"], 123)
        self.assertIsNone(state["review_decision"])
        self.assertEqual(state["review_history"][0]["changes"]["budget_krw"]["after"]["value"], 123)

    def test_edit_unresolved_pauses_again(self):
        first = self.start()
        second = self.edit(first, 111)
        self.assertEqual(second["status"], "paused")
        self.assertNotEqual(first["interrupts"][0]["id"], second["interrupts"][0]["id"])
        self.assertEqual(self.events(), ["t1", "t15", "t15"])

    def test_old_interrupt_response_rejected(self):
        first = self.start()
        self.edit(first, 111)
        with self.assertRaises(ValueError):
            self.resume(first)

    def test_completed_run_cannot_resume_again(self):
        first = self.start()
        self.resume(first)
        with self.assertRaises(ValueError):
            self.resume(first)

    def test_bad_response_keeps_pause(self):
        first = self.start()
        with self.assertRaises(ValueError):
            self.resume(first, note=" ")
        self.assertEqual(review_status("case1", db_path=self.db, graph_factory=build_test_graph)["status"], "paused")
        self.assertEqual(self.resume(first)["status"], "completed")

    def test_no_corrections_hidden_in_approval(self):
        first = self.start()
        with self.assertRaises(ValueError):
            self.resume(first, corrections={"budget_krw": {"value": 123}})

    def test_human_confirmed_budget_replaces_automatic_value_before_t2(self):
        """사업금액 원문 확인 건은 사유만으로 재개할 수 없고, 직접 입력값을 T2 전 State에 반영한다."""
        rfp = RFPAnalysisResult().model_dump(mode="json")
        automatic = {"value": 111_000_000, "source_page": 1, "source_excerpt": "자동 추출 사업금액 111,000,000원",
                     "confidence": "low", "score": 0.4, "source_document": "rfp_pdf", "page_type": "body_page",
                     "invalid_reason": None}
        rfp["basic_info"]["budget_krw"] = deepcopy(automatic)
        rfp["basic_info_candidates"]["budget_krw"] = [deepcopy(automatic)]
        rfp["project_summary"]["budget_krw"] = automatic["value"]
        state = {
            "rfp": rfp,
            "verification": {"status": "human_review", "categories": {
                "amount": {"claims": [{"field": "budget_krw", "status": "human_review"}]},
            }},
            "review_history": [],
        }
        base_response = {"action": "approve", "reviewer": "테스트 담당자", "note": "원문 확인", "corrections": {}}
        with patch("bid_review.rag.hitl_review.interrupt", return_value=base_response):
            with self.assertRaisesRegex(ValueError, "사업금액 원문 확인"):
                pause_for_human_review(state)

        response = {**base_response, "confirmed_budget_krw": 987_654_321}
        with patch("bid_review.rag.hitl_review.interrupt", return_value=response):
            update = pause_for_human_review(state)
        self.assertEqual(update["decision"], "human_approved_for_continuation")
        self.assertEqual(update["review_history"][0]["changes"]["budget_krw"]["before"]["value"], 111_000_000)
        self.assertEqual(update["rfp"]["basic_info"]["budget_krw"]["value"], 987_654_321)
        self.assertEqual(update["rfp"]["project_summary"]["budget_krw"], 987_654_321)
        self.assertEqual(update["human_budget_override"], {"value": 987_654_321, "label": "담당자 직접 입력"})
        self.assertEqual(update["review_history"][0]["changes"]["budget_krw"]["after"]["value"], 987_654_321)
        self.assertEqual(route_after_human_review(update), "company_match")
        scale = review_project_scale(RFPAnalysisResult.model_validate(update["rfp"]), 500_000_000)
        self.assertEqual(scale.amount_krw, 987_654_321)
        self.assertEqual(scale.status, "기준 충족")

    def test_identity_cannot_be_edited(self):
        first = self.start()
        with self.assertRaises(ValueError):
            self.resume(first, "edit", corrections={"notice_number": {"value": "other"}})

    def test_source_change_blocks_resume(self):
        first = self.start()
        self.pdf.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.resume(first)

    def test_thread_reuse_rejected(self):
        self.start()
        with self.assertRaises(ValueError):
            self.start()

    def test_separate_threads_do_not_mix(self):
        one = self.start("one")
        self.start("two")
        self.resume(one, "reject")
        two = review_status("two", db_path=self.db, graph_factory=build_test_graph)
        self.assertEqual(two["status"], "paused")
        self.assertEqual(two["state"]["review_history"], [])

    def test_missing_source_page_rejected(self):
        first = self.start()
        with self.assertRaises(ValueError):
            self.resume(first, "edit", corrections={"budget_krw": {
                "value": 123, "source_page": None, "source_excerpt": "근거", "source_document": "rfp_pdf"}})

    def test_other_document_not_in_run_rejected(self):
        first = self.start()
        with self.assertRaises(ValueError):
            self.resume(first, "edit", corrections={"budget_krw": {
                "value": 123, "source_page": 1, "source_excerpt": "근거", "source_document": "notice_pdf"}})

    def test_audit_not_duplicated_on_resume(self):
        first = self.start()
        second = self.edit(first, 111)
        result = self.resume(second, "reject")
        self.assertEqual([x["action"] for x in result["state"]["review_history"]], ["edit", "reject"])

    def test_real_process_restart(self):
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker-start", str(self.pdf), str(self.db)],
                               check=True, capture_output=True, text=True, encoding="utf-8",
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"})  # Windows 기본(cp949) 대신 UTF-8
        first = json.loads(child.stdout)
        result = self.resume(first)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.events().count("t1"), 1)

    def test_cli_response_template_preserves_edits_and_db_path(self):
        result = self.start()
        module = runpy.run_path(str(ROOT / "scripts/run_hitl_review.py"))
        output = io.StringIO()
        with redirect_stdout(output):
            module["save_result"](result, self.folder / "ui", self.db)
        self.assertIn(str(self.db), output.getvalue())
        response_path = next((self.folder / "ui/case1").glob("response_*.json"))
        reply = json.loads(response_path.read_text(encoding="utf-8"))
        reply["note"] = "아직 검토 중인 사용자 입력"
        response_path.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            module["save_result"](result, self.folder / "ui", self.db)
        self.assertEqual(json.loads(response_path.read_text(encoding="utf-8"))["note"], reply["note"])

    def test_production_graph_wiring(self):
        from bid_review.rag.workflow import create_bid_review_graph
        from langgraph.checkpoint.memory import InMemorySaver
        graph = create_bid_review_graph(checkpointer=InMemorySaver())
        edges = {(edge.source, edge.target) for edge in graph.get_graph().edges}
        self.assertIn(("human_review", "t15_verify"), edges)
        self.assertIn(("human_review", "t2_company_rag_retrieval"), edges)
        self.assertIn(("human_review", END), edges)
        self.assertIn(("t4_report", "t4_validate"), edges)

    def test_production_graph_approve_reaches_real_t4(self):
        # 실제 Workflow·T4·검증을 실행하되 추출·검증 응답·회사 매칭·검색은 고정 대역을 쓴다.
        import bid_review.rag.workflow as w
        rfp = RFPAnalysisResult()
        verification = w.CoreInfoVerification(document_id="fixture", status=w.VerificationStatus.HUMAN_REVIEW,
                                               categories={}, routing_reasons=["테스트용 검토"])
        capability = CapabilityMatchingResult(fit_score={"value": 0, "formula": "테스트용"})
        with patch.object(w, "RFPExtractor") as extractor, patch.object(w, "T15Verifier") as verifier, \
             patch.object(w, "CapabilityMatcher") as matcher, patch.object(w.BidReviewCrew, "_load_profile"), \
             patch.object(w, "project_profile", return_value="fixture"), \
             patch.object(w, "search_similar_projects", return_value=[]):
            extractor.return_value.analyze.return_value = rfp
            verifier.return_value.verify.return_value = verification
            matcher.return_value.analyze.return_value = capability
            first = start_review(self.pdf, thread_id="real-graph", db_path=self.db,
                                 graph_factory=w.create_bid_review_graph)
            self.assertEqual(first["status"], "paused")
            result = resume_review("real-graph", first["interrupts"][0]["id"],
                {"action": "approve", "reviewer": "테스트 담당자", "note": "연결 검증용 승인", "corrections": {}},
                db_path=self.db, graph_factory=w.create_bid_review_graph)
            # 승인 → T2·T3·T4 → t4_route. 검증 needs_review라 최종 검토(final_review)에서 다시 멈춘다.
            self.assertEqual(result["status"], "paused")
            self.assertEqual(result["interrupts"][0]["value"]["kind"], "final_review")
            self.assertIn("report", result["state"])
            self.assertEqual(result["state"]["report_validation"]["status"], "needs_review")
            done = resume_review("real-graph", result["interrupts"][0]["id"],
                {"action": "override", "reviewer": "본부장", "note": "근거 확인 후 보류", "final_decision": "보류"},
                db_path=self.db, graph_factory=w.create_bid_review_graph)
            self.assertEqual(done["status"], "completed")
            self.assertEqual(done["state"]["final_decision"], "보류")
            self.assertEqual(done["state"]["decision"], "final_review_complete")
            self.assertEqual([e["node"] for e in done["state"]["execution_history"]][-3:], ["t4_validate", "t4_route", "final_review"])
            self.assertEqual(extractor.return_value.analyze.call_count, 1)
            self.assertEqual(verifier.return_value.verify.call_count, 1)
            self.assertEqual(matcher.return_value.analyze.call_count, 1)

    def test_web_run_grows_indexes(self):
        import os
        os.environ["BID_REVIEW_INDEX_RUN_DOCS"] = "1"  # conftest가 끈 이번 문서 색인을 이 테스트에서만 켠다(ensure_indexed는 대역)
        self.addCleanup(os.environ.__setitem__, "BID_REVIEW_INDEX_RUN_DOCS", "0")
        # 웹 실행(grow_indexes=True): T1.5 전에 문서를 검색 색인에 넣고, T3 관련 후보가 부족하면 과거 사업을 확장해 다시 검색한다.
        import bid_review.rag.workflow as w
        verification = w.CoreInfoVerification(document_id="fixture", status=w.VerificationStatus.HUMAN_REVIEW,
                                               categories={}, routing_reasons=["테스트용 검토"])
        far = {"notice_id": "A-000", "title": "먼 사업", "similarity": 0.71, "rerank_score": 0, "rerank_label": "분야 다름"}
        near = {"notice_id": "B-000", "title": "가까운 사업", "similarity": 0.8, "rerank_score": 2, "rerank_label": "관련"}
        searches = iter([[far], [far, near]])
        with patch.object(w, "RFPExtractor") as extractor, patch.object(w, "T15Verifier") as verifier, \
             patch.object(w, "CapabilityMatcher") as matcher, patch.object(w.BidReviewCrew, "_load_profile"), \
             patch.object(w, "project_profile", return_value="fixture"), \
             patch.object(w, "ensure_indexed", return_value="indexed 3 (semantic: added)") as indexed, \
             patch.object(w, "search_similar_projects", side_effect=lambda *a, **kw: next(searches)), \
             patch.object(w, "rerank_projects", side_effect=lambda query, results: (results, "done")), \
             patch.object(w, "expand_past_projects", return_value={"status": "expanded 1", "added": ["B-000"]}) as expand:
            extractor.return_value.analyze.return_value = RFPAnalysisResult()
            verifier.return_value.verify.return_value = verification
            matcher.return_value.analyze.return_value = CapabilityMatchingResult(fit_score={"value": 0, "formula": "테스트용"})
            first = start_review(self.pdf, thread_id="grow", db_path=self.db, graph_factory=w.create_bid_review_graph,
                                 grow_indexes=True)
            self.assertEqual(first["state"]["rag_index_status"], {"rfp": "indexed 3 (semantic: added)"})
            result = resume_review("grow", first["interrupts"][0]["id"],
                {"action": "approve", "reviewer": "테스트 담당자", "note": "확장 검증용 승인", "corrections": {}},
                db_path=self.db, graph_factory=w.create_bid_review_graph)
            self.assertEqual(indexed.call_count, 1)
            self.assertEqual(expand.call_count, 1)
            self.assertEqual([p["notice_id"] for p in result["state"]["similar_projects"]], ["A-000", "B-000"])
            self.assertEqual(result["state"]["t3_expansion"]["status"], "expanded 1")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker-start":
        print(json.dumps(start_review(sys.argv[2], thread_id="case1", db_path=sys.argv[3],
                                     graph_factory=build_test_graph), ensure_ascii=False))
    else:
        unittest.main(verbosity=2)
