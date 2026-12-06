"""로컬 단일 작업자용 SQLite 체크포인트 실행기. 프로세스 종료 후에도 재개 가능하다."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import time

try:  # macOS·Linux
    import fcntl
except ImportError:  # Windows에는 fcntl이 없다. 같은 잠금을 msvcrt로 건다.
    fcntl = None
    import msvcrt
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command

from ..settings import PROJECT_ROOT, resolve_company_path
from . import review_memory
from .hitl_review import validate_review_response

DEFAULT_DB = PROJECT_ROOT / "outputs/langgraph_checkpoints/reviews.sqlite3"


def _factory(checkpointer, store=None):
    from .workflow import create_bid_review_graph
    return create_bid_review_graph(checkpointer=checkpointer, store=store)


def _config(thread_id: str) -> dict[str, Any]:
    if not isinstance(thread_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", thread_id):
        raise ValueError("thread_id는 영문·숫자·밑줄·점·하이픈으로 된 1~101자 식별자여야 합니다.")
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 100}


def _fingerprint(path: str | Path) -> dict[str, str]:
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    digest = hashlib.sha256()
    with resolved.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return {"path": str(resolved), "sha256": digest.hexdigest()}


@contextmanager
def _exclusive(lock_file):
    """다른 프로세스가 잠금을 풀 때까지 기다렸다가 배타 잠금을 건다(운영체제별)."""
    if fcntl is not None:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)
        return
    while True:  # msvcrt.LK_LOCK은 10초 뒤 OSError를 내므로, 풀릴 때까지 다시 시도한다
        lock_file.seek(0)
        try:
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            break
        except OSError:
            time.sleep(0.1)
    try:
        yield
    finally:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def _memory_store(db_path: Path):
    """thread를 넘어 남는 담당자 검토 메모리(M52). checkpoint DB 옆 별도 파일."""
    with SqliteStore.from_conn_string(str(db_path.with_name("review_memory.sqlite3"))) as store:
        store.setup()
        yield store


def recall_memories(scope, *, exclude_run=None, db_path=DEFAULT_DB) -> list[dict[str, Any]]:
    """웹 화면용: 같은 범위(수요기관 또는 공고번호)의 과거 검토 메모(참고용). 그래프를 열지 않고 store만 읽는다."""
    path = Path(db_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _memory_store(path) as store:
        return review_memory.recall(store, scope, exclude_run=exclude_run)


@contextmanager
def _open(db_path, graph_factory):
    path = Path(db_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    # 이 실행기를 통한 동시 재개를 직렬화한다. 다른 thread의 오래된 응답도 별도로 검사한다.
    with path.with_suffix(path.suffix + ".lock").open("a+") as lock, _exclusive(lock):
        with SqliteSaver.from_conn_string(str(path)) as saver, _memory_store(path) as store:
            yield graph_factory(saver, store=store)


def _snapshot(graph, thread_id: str) -> dict[str, Any]:
    snapshot = graph.get_state(_config(thread_id))
    if not snapshot.values:
        raise ValueError("해당 thread_id의 저장된 실행이 없습니다.")
    interruptions = [{"id": entry.id, "value": entry.value}
                     for task in snapshot.tasks for entry in task.interrupts]
    errors = [str(task.error) for task in snapshot.tasks if task.error]
    status = "paused" if interruptions else "failed" if errors else "incomplete" if snapshot.next else "completed"
    return {"thread_id": thread_id, "status": status, "next_nodes": list(snapshot.next),
            "interrupts": interruptions, "task_errors": errors, "state": dict(snapshot.values)}


NODE_LABELS = {
    "__start__": "입력", "t1_extract": "T1 RFP 추출", "g2b_notice_lookup": "나라장터 공고 조회",
    "t15_verify": "T1.5 핵심정보 검증", "t15_route": "T1.5 다음 단계 결정", "targeted_retrieval": "T1.5 추가 근거 검색",
    "t15_reverify": "T1.5 재검증", "t1_reanalyze": "T1 항목 재추출", "human_review": "담당자 검토",
    "analysis_fork": "T2·T3 병렬 분기", "t2_company_rag_retrieval": "T2 회사자료 검색", "t2_company_match": "T2 회사 역량 분석",
    "t3_similar_projects": "T3 유사 과거 사업", "t3_live_awards": "T3 낙찰 정보", "t23_evaluate": "T2·T3 평가",
    "t4_report": "T4 보고서 작성", "t4_validate": "T4 보고서 검증",
    "t4_route": "T4 이후 다음 단계 결정", "final_review": "최종 검토(결재)",
}


def state_timeline(thread_id, *, db_path=DEFAULT_DB, graph_factory=_factory) -> list[dict[str, Any]]:
    """M3 Time Travel: get_state_history로 저장된 checkpoint를 시간순으로 읽는다. 읽기 전용(재실행·분기 없음)."""
    config = _config(thread_id)
    with _open(db_path, graph_factory) as graph:
        snapshots = list(graph.get_state_history(config))[::-1]  # 최신순으로 오므로 뒤집는다
    if not snapshots:
        raise ValueError("해당 thread_id의 저장된 실행이 없습니다.")
    timeline, previous = [], None
    for snap in snapshots:
        if previous is not None:  # 이 checkpoint는 직전 checkpoint의 next 노드가 실행된 결과다
            values, before = snap.values, previous.values
            timeline.append({
                "step": snap.metadata.get("step"),
                "checkpoint_id": snap.config["configurable"]["checkpoint_id"],
                "at": snap.created_at,
                "completed": [NODE_LABELS.get(node, node) for node in previous.next],
                "next": [NODE_LABELS.get(node, node) for node in snap.next],
                "paused": any(task.interrupts for task in snap.tasks),
                "verification_status": (values.get("verification") or {}).get("status"),
                "decision": values.get("decision"),
                "added_keys": sorted(set(values) - set(before)),
                "changed_keys": sorted(key for key in set(values) & set(before) if values[key] != before[key]
                                       and key != "execution_history"),
            })
        previous = snap
    return timeline


def start_review(pdf_path, *, company_path=None, notice_pdf_path=None, notice_no=None, notice_order="000",
                 retrieval_limit=2, thread_id=None, db_path=DEFAULT_DB, graph_factory=_factory, grow_indexes=False):
    thread_id = thread_id or uuid4().hex
    config = _config(thread_id)
    if isinstance(retrieval_limit, bool) or not isinstance(retrieval_limit, int) or not 0 <= retrieval_limit <= 3:
        raise ValueError("retrieval_limit은 0~3 정수여야 합니다.")
    company_path = resolve_company_path(company_path)  # 생략하면 기본 회사 자료(data/company/company)
    inputs = {"pdf_path": pdf_path, "notice_pdf_path": notice_pdf_path, "company_path": company_path}
    fingerprints = {key: _fingerprint(value) for key, value in inputs.items() if value is not None}
    initial = {key: fingerprints[key]["path"] if key in fingerprints else None for key in inputs}
    initial.update(notice_no=notice_no, notice_order=notice_order, retrieval_limit=retrieval_limit,
                   run_id=thread_id, source_fingerprints=fingerprints, review_history=[],
                   grow_indexes=bool(grow_indexes))  # 웹 실행만 True: 색인 자동 확장(T1.5 문서 추가, T3 과거 사업 확장)
    with _open(db_path, graph_factory) as graph:
        if graph.get_state(config).values:
            raise ValueError("이미 사용한 thread_id입니다. 기존 실행은 status/resume으로 확인하세요.")
        graph.invoke(initial, config)
        return _snapshot(graph, thread_id)


def pending_kind(snapshot: dict[str, Any]) -> str | None:
    """멈춘 지점의 종류: bid_review(T1.5 담당자 검토) / final_review(T4 뒤 최종 검토) / None."""
    if snapshot.get("status") != "paused" or not snapshot.get("interrupts"):
        return None
    return (snapshot["interrupts"][0].get("value") or {}).get("kind")


def review_status(thread_id, *, db_path=DEFAULT_DB, graph_factory=_factory):
    _config(thread_id)
    with _open(db_path, graph_factory) as graph:
        return _snapshot(graph, thread_id)


def resume_review(thread_id, interrupt_id, response, *, db_path=DEFAULT_DB, graph_factory=_factory):
    _config(thread_id)
    with _open(db_path, graph_factory) as graph:
        snapshot = _snapshot(graph, thread_id)
        pending = snapshot["interrupts"]
        if snapshot["status"] != "paused" or len(pending) != 1 or pending[0]["id"] != interrupt_id:
            raise ValueError("현재 중단 지점과 일치하지 않는 응답입니다. 최신 status를 확인하세요.")
        state = snapshot["state"]
        for key, stored in (state.get("source_fingerprints") or {}).items():
            if state.get(key) != stored["path"] or _fingerprint(stored["path"]) != stored:
                raise ValueError(f"입력 파일이 변경됐습니다: {key}. 새 실행으로 검토해야 합니다.")
        # 잘못된 응답은 체크포인트에 전달하기 전에 거부한다. 중단 상태를 그대로 유지한다.
        if (pending[0].get("value") or {}).get("kind") == "final_review":  # T4 뒤 최종 검토(결재)
            from .final_review import validate_final_review_response  # noqa: PLC0415
            validate_final_review_response(response, state)
            clean = dict(response)
        else:
            clean = validate_review_response(response, state)
            # 정규화된 후보의 내부 메타데이터 대신 원래 네 필드 응답을 전달한다.
            clean["corrections"] = response.get("corrections", {})
        graph.invoke(Command(resume=clean), _config(thread_id))
        return _snapshot(graph, thread_id)
