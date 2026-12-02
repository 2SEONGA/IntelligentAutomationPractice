"""M52 장기 메모리(11주차 Module 5): 담당자 검토 결과를 thread를 넘어 수요기관(또는 공고)별로 기억한다.

- 쓰기: 담당자 검토 Node가 `get_store()`로 받은 LangGraph Store에 `put` (namespace = ("review_memory", 범위)).
- 범위: 수요기관을 알면 수요기관, 모르면 공고번호(offline 업로드는 나라장터 조회를 안 해 기관명이 비는 경우가 많다).
- 읽기: 다음 검토에서 같은 범위의 과거 메모를 `search`로 찾아 **참고로만** 보여준다. 판정에는 쓰지 않는다.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import logging
from typing import Any
from uuid import uuid4

NAMESPACE = "review_memory"
RECALL_LIMIT = 5
log = logging.getLogger(__name__)


def _namespace(scope: str) -> tuple[str, str]:
    """Store namespace 라벨에는 '.'을 쓸 수 없다(기관명 "(주)A.B" 등). 해시로 만들고 원래 이름은 값에만 둔다."""
    return NAMESPACE, hashlib.sha256(scope.encode("utf-8")).hexdigest()[:32]


def current_store():
    """그래프를 store와 함께 compile했으면 Node 안에서 그 store를, 아니면 None(테스트·CLI 그래프)."""
    try:
        from langgraph.config import get_store
        return get_store()
    except Exception:  # Node 밖이거나 store 없이 compile한 그래프
        return None


def _value(field: Any) -> Any:
    return field.get("value") if isinstance(field, dict) else None


def buyer_of(state: dict[str, Any]) -> str | None:
    """나라장터 공고의 수요기관을 우선, 없으면 T1이 추출한 발주기관."""
    notice = (state.get("g2b_notice_lookup") or {}).get("notice") or {}
    buyer = notice.get("dminsttNm") or _value(((state.get("rfp") or {}).get("basic_info") or {}).get("procuring_entity"))
    return str(buyer or "").strip() or None


def scope_of(state: dict[str, Any]) -> tuple[str, str] | None:
    """(namespace 키, 화면 표시). 수요기관 우선, 없으면 공고번호. 둘 다 없으면 기억하지 않는다."""
    buyer = buyer_of(state)
    if buyer:
        return buyer, f"같은 수요기관 · {buyer}"
    notice_no = state.get("notice_no") or (state.get("case_identity") or {}).get("notice_no")
    return (f"notice:{notice_no}", f"같은 공고 · {notice_no}") if notice_no else None


def remember(store, state: dict[str, Any], audit: dict[str, Any], confirmed_budget_krw: int | None = None) -> None:
    """담당자 검토 1건을 기억한다. 원문·개인정보 대신 판단에 필요한 요약만 남긴다."""
    scope, buyer = scope_of(state), buyer_of(state)
    if store is None or scope is None:
        return
    basic = (state.get("rfp") or {}).get("basic_info") or {}
    value = {
        "run_id": state.get("run_id"), "at": audit["at"], "buyer": buyer,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        "project_name": _value(basic.get("project_name")),
        "notice_no": state.get("notice_no") or (state.get("case_identity") or {}).get("notice_no"),
        "action": audit["action"], "note": audit["note"],
        "changed_fields": {field: _value(change.get("after")) for field, change in audit["changes"].items()},
        "confirmed_budget_krw": confirmed_budget_krw,
        # "amount: retrieve_more — 긴 설명"에서 앞의 항목·상태만 남긴다
        "issues": [str(reason).split(" — ")[0][:80] for reason in
                   (state.get("routing_reasons") or (state.get("verification") or {}).get("routing_reasons") or [])[:5]],
        "scope": scope[0],
    }
    try:  # 메모리는 참고용이다. 저장 실패가 담당자 검토 재개를 막으면 안 된다.
        store.put(_namespace(scope[0]), uuid4().hex, value)
    except Exception:
        log.exception("담당자 검토 메모리 저장 실패(검토는 계속 진행)")


def recall(store, scope: str | None, *, exclude_run: str | None = None, limit: int = RECALL_LIMIT) -> list[dict[str, Any]]:
    """같은 범위(scope_of의 키)의 다른 실행에서 남긴 검토 메모, 최신순."""
    if store is None or not scope:
        return []
    try:
        found = store.search(_namespace(scope), limit=100)
    except Exception:
        log.exception("담당자 검토 메모리 조회 실패(빈 목록으로 진행)")
        return []
    items = [item.value for item in found if item.value.get("run_id") != exclude_run]
    # 검토 시각(at)과 store의 updated_at은 초 단위라 겹칠 수 있어 저장 시각(마이크로초)으로 정렬한다.
    return sorted(items, key=lambda value: value.get("saved_at") or "", reverse=True)[:limit]
