"""확인 필요한 법적 필수 조건: RAG → 웹 검색 → 출처 있는 분명한 판단만 반영, 아니면 보류."""
from datetime import date

import pytest

from bid_review import evidence_search
from bid_review.evidence_search import EvidenceResolver
from bid_review.models import ParticipationCondition


def missing() -> ParticipationCondition:
    return ParticipationCondition(id="disqualification", label="결격 사유(부정당제재 등)", category="법적 필수",
                                  status="정보 없음", basis="부정당제재 여부 정보 없음", texts=["부정당업자로 제재를 받지 아니한 자"])


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence_search, "cache_path", lambda: tmp_path / "verified.json")


def resolver(answer: str, urls=(), hits=()):
    calls = []

    def judge(prompt, domains):
        calls.append(prompt)
        return answer, list(urls)
    r = EvidenceResolver(None, web_judge=judge, rag_search=lambda q: list(hits), today=date(2026, 12, 6))
    return r, calls


def test_clear_answer_with_official_source_updates_and_caches() -> None:
    r, calls = resolver('{"status": "met", "evidence": "나라장터 부정당제재 조회 결과 없음", "sources": []}',
                        urls=["https://www.g2b.go.kr/pt/menu/selectSubFrame.do?x=1"])
    updated = r.resolve(missing())
    assert updated.status == "충족" and updated.source.startswith("웹 검색: www.g2b.go.kr")
    again, calls2 = resolver('{"status": "unclear"}')
    assert again.resolve(missing()).status == "충족" and not calls2, "캐시를 쓰고 다시 검색하지 않음"


def test_rag_record_can_be_the_source() -> None:
    r, _ = resolver('{"status": "met", "evidence": "업종 등록 기록", "sources": ["rag:AUTO-G2B-101"]}',
                    hits=[{"id": "AUTO-G2B-101", "text": "나라장터 등록 업종: 소프트웨어사업자"}])
    assert r.resolve(missing()).source == "회사 자료 RAG: AUTO-G2B-101"


@pytest.mark.parametrize("answer,urls", [
    ('{"status": "unclear", "evidence": "모름", "sources": []}', ["https://www.g2b.go.kr/x"]),
    ('{"status": "met", "evidence": "블로그에 따르면", "sources": ["https://blog.example.com/a"]}', ["https://blog.example.com/a"]),
    ('{"status": "met", "evidence": "출처 없음", "sources": []}', []),
    ("JSON이 아닌 답", ["https://www.g2b.go.kr/x"]),
])
def test_vague_or_unofficial_answers_keep_hold(answer, urls) -> None:
    r, _ = resolver(answer, urls=urls)
    assert r.resolve(missing()) is None


def test_without_model_only_attaches_rag_candidates() -> None:
    r = EvidenceResolver(None, allow_web=False, rag_search=lambda q: [{"id": "CAP-1", "text": "-"}])
    updated = r.resolve(missing())
    assert updated.status == "정보 없음" and "CAP-1" in updated.basis


def test_cost_is_computed_logged_and_ledgered(tmp_path) -> None:
    usage = {"model": "gpt-5.4-mini", "input_tokens": 12_000, "cached_input_tokens": 2_000, "output_tokens": 500, "web_search_calls": 2}

    def judge(prompt, domains):
        return '{"status": "unclear"}', [], usage
    r = EvidenceResolver(None, web_judge=judge, rag_search=lambda q: [], today=date(2026, 12, 6))
    assert r.resolve(missing()) is None
    # 10,000×0.75/1M + 2,000×0.075/1M + 500×4.5/1M + 2×0.01
    expected = round(0.0075 + 0.00015 + 0.00225 + 0.02, 6)
    assert r.cost_usd == expected and r.log[-1]["cost_usd"] == expected
    summary = evidence_search.cost_summary(date(2026, 12, 6))
    assert summary["requests"] == 1 and summary["total_usd"] == round(expected, 4)
