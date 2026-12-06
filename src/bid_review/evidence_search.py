"""확인이 필요한 법적 필수 조건을 스스로 찾아 확인한다 (Agentic 검색).

참가 조건 판정에서 회사 정보로 판단할 수 없는(정보 없음) 법적 필수 조건마다:
1. RAG: 회사 정보(기본 회사 자료 + 자동 수집 기록)에서 관련 기록을 검색한다.
2. 웹 검색: OpenAI Responses API의 web_search 도구로, 허용한 공식 도메인(나라장터·공공데이터포털·SW산업정보종합시스템·
   전자공시 등)만 모델이 필요한 만큼 검색한다. 모델은 RAG 결과와 검색 결과를 보고 충족/미충족/불명확을 판단한다.
3. 출처(RAG 기록 ID 또는 허용 도메인 URL)가 붙은 분명한 판단만 받아들여 조건을 갱신하고 회사 정보 캐시에 저장한다.
   결과가 모호하거나 없으면 바꾸지 않는다 → 보류(담당자 확인 필요).

설정: config/settings.yaml evidence_search. OPENAI_API_KEY가 없거나 BID_REVIEW_WEB_SEARCH=0이면 웹 검색은 하지 않는다.
비용: 요청마다 사용량(토큰·검색 횟수)으로 비용을 계산해 outputs/company/web_search_costs.jsonl에 쌓는다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .models import ParticipationCondition
from .settings import PROJECT_ROOT, load_settings

WEB_ENV = "BID_REVIEW_WEB_SEARCH"
DEFAULT_DOMAINS = ["g2b.go.kr", "data.go.kr", "swit.or.kr", "sw.or.kr", "dart.fss.or.kr", "kind.krx.co.kr",
                   "egroup.go.kr", "ftc.go.kr", "itcenentec.com"]
COMPANY = "㈜아이티센엔텍(구 쌍용정보통신㈜), 사업자등록번호 202-81-32975"

# web 판단 함수: (prompt, allowed_domains) -> (모델 출력 텍스트, 인용 URL 목록[, 사용량 dict])
WebJudge = Callable[[str, list[str]], tuple]

# 가격(USD, 2026-12 OpenAI 공식 가격표 기준). config/settings.yaml evidence_search.pricing으로 바꿀 수 있다.
DEFAULT_PRICING = {"input_per_1m": 0.75, "cached_input_per_1m": 0.075, "output_per_1m": 4.50, "web_search_per_call": 0.01}


def estimate_cost(usage: dict[str, int], pricing: dict[str, float] | None = None) -> float:
    """OpenAI 응답 사용량 → 비용(USD). 검색 결과 토큰은 입력 토큰에 포함되어 모델 요금으로 계산된다."""
    p = {**DEFAULT_PRICING, **(pricing or {})}
    cached = usage.get("cached_input_tokens", 0)
    fresh = max(usage.get("input_tokens", 0) - cached, 0)
    return round(fresh / 1e6 * p["input_per_1m"] + cached / 1e6 * p["cached_input_per_1m"]
                 + usage.get("output_tokens", 0) / 1e6 * p["output_per_1m"]
                 + usage.get("web_search_calls", 0) * p["web_search_per_call"], 6)


def cost_ledger_path() -> Path:
    return cache_path().parent / "web_search_costs.jsonl"


def record_cost(entry: dict[str, Any]) -> None:
    path = cost_ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def cost_summary(today: date | None = None) -> dict[str, Any]:
    """화면 표시용 누적 비용: 전체·이번 달 (USD, 호출 수)."""
    month = (today or date.today()).isoformat()[:7]
    total = this_month = 0.0
    calls = 0
    try:
        lines = cost_ledger_path().read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        total += row.get("cost_usd", 0)
        calls += 1
        if str(row.get("at", "")).startswith(month):
            this_month += row.get("cost_usd", 0)
    return {"requests": calls, "total_usd": round(total, 4), "this_month_usd": round(this_month, 4)}


def _openai_key() -> str:
    """OPENAI_API_KEY: 프로세스 환경변수 → 프로젝트 .env (웹 작업 프로세스는 .env를 따로 읽지 않을 수 있다)."""
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    from dotenv import load_dotenv  # noqa: PLC0415
    load_dotenv(PROJECT_ROOT / ".env")
    return os.environ.get("OPENAI_API_KEY", "")


def _config() -> dict[str, Any]:
    return load_settings().get("evidence_search") or {}


def cache_path() -> Path:
    value = Path(_config().get("cache_file") or "outputs/company/verified_conditions.json")
    return value if value.is_absolute() else PROJECT_ROOT / value


# 공고 문구와 관계없이 회사에 대한 같은 사실을 묻는 조건(예: 부정당제재 여부)은 조건 종류로만 캐시한다.
COMPANY_LEVEL = {"disqualification", "g2b_registration"}


def _key(condition: ParticipationCondition) -> str:
    if condition.id in COMPANY_LEVEL:
        return condition.id
    digest = hashlib.sha1(" ".join(condition.texts).encode("utf-8")).hexdigest()[:12]
    return f"{condition.id}:{digest}"


def web_search_status() -> str:
    """화면 표시용: 웹 검색을 실제로 쓸 수 있는지."""
    cfg = _config()
    if not cfg.get("enabled", True) or not cfg.get("web", True):
        return "꺼짐(설정)"
    if os.environ.get(WEB_ENV, "1") == "0":
        return "꺼짐(환경변수)"
    return "사용 가능" if _openai_key() else "사용 불가(OPENAI_API_KEY 없음)"


def _domain_ok(url: str, domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in domains)


def openai_web_judge(model: str) -> WebJudge:
    from openai import OpenAI  # noqa: PLC0415 — openai가 없으면 웹 검색만 꺼진다

    client = OpenAI()

    def judge(prompt: str, domains: list[str]) -> tuple[str, list[str]]:
        response = client.responses.create(model=model, input=prompt,
                                           tools=[{"type": "web_search", "filters": {"allowed_domains": domains}}])
        urls = []
        raw = getattr(response, "usage", None)
        details = getattr(raw, "input_tokens_details", None)
        usage = {"model": model, "input_tokens": int(getattr(raw, "input_tokens", 0) or 0),
                 "cached_input_tokens": int(getattr(details, "cached_tokens", 0) or 0),
                 "output_tokens": int(getattr(raw, "output_tokens", 0) or 0),
                 "web_search_calls": sum(getattr(i, "type", "") == "web_search_call" for i in getattr(response, "output", []) or [])}
        for item in getattr(response, "output", []) or []:
            for part in getattr(item, "content", []) or []:
                for note in getattr(part, "annotations", []) or []:
                    if getattr(note, "type", "") == "url_citation" and getattr(note, "url", None):
                        urls.append(note.url)
        return response.output_text or "", urls, usage
    return judge


class EvidenceResolver:
    """정보 없음인 법적 필수 조건을 RAG → 웹 검색 순으로 확인한다."""

    def __init__(self, profile_path: str | Path | None, *, web_judge: WebJudge | None = None, allow_web: bool = True,
                 rag_search: Callable[[str], list[dict]] | None = None, today: date | None = None):
        cfg = _config()
        self.profile_path = Path(profile_path) if profile_path else None
        self.domains = list(cfg.get("allowed_domains") or DEFAULT_DOMAINS)
        self.max_conditions = int(cfg.get("max_conditions", 5))
        self.pricing = cfg.get("pricing") or {}
        self.cost_usd = 0.0
        self.cache_days = int(cfg.get("cache_days", 30))
        self.today = today or date.today()
        self.log: list[dict[str, Any]] = []
        self._rag = rag_search
        self._web = web_judge
        if self._web is None and allow_web and cfg.get("web", True) and os.environ.get(WEB_ENV, "1") != "0" \
                and _openai_key():
            try:
                self._web = openai_web_judge(cfg.get("model", "gpt-5.4-mini"))
            except Exception as exc:  # noqa: BLE001
                self.log.append({"step": "web", "status": f"사용 불가: {type(exc).__name__}"})

    # --- 캐시: 확인된 결과는 회사 정보로 저장해 다음 검토에서 다시 쓴다 ---
    def _load_cache(self) -> dict[str, Any]:
        try:
            return json.loads(cache_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, key: str, entry: dict[str, Any]) -> None:
        cache = self._load_cache()
        cache[key] = entry
        cache_path().parent.mkdir(parents=True, exist_ok=True)
        cache_path().write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    # --- 1) RAG ---
    def _rag_hits(self, condition: ParticipationCondition) -> list[dict]:
        query = " ".join([condition.label, *condition.texts])[:300]
        if self._rag is not None:
            return self._rag(query)
        if not self.profile_path or not self.profile_path.is_file():
            return []
        try:
            from .rag.company_retriever import search_company_evidence  # noqa: PLC0415
            hits = search_company_evidence(query, limit=5, source_path=self.profile_path,
                                           database_path=PROJECT_ROOT / "outputs/rag/company_retrieval_profile.sqlite3")
        except Exception as exc:  # noqa: BLE001 — 색인 실패가 검토를 막으면 안 된다
            self.log.append({"step": "rag", "condition": condition.label, "status": f"실패: {type(exc).__name__}"})
            return []
        return [{"id": h.record_id, "text": h.text[:400]} for h in hits]

    # --- 2) 웹 검색 + 판단 ---
    def _prompt(self, condition: ParticipationCondition, hits: list[dict]) -> str:
        rag = "\n".join(f"- [rag:{h['id']}] {h['text']}" for h in hits) or "- (관련 기록 없음)"
        return (
            "당신은 공공입찰 참가자격 검증 담당자입니다. 아래 회사가 공고의 참가 조건을 충족하는지 판단하세요.\n"
            f"회사: {COMPANY}\n조건: {condition.label}\n공고문 원문:\n" + "\n".join(f"- {t}" for t in condition.texts) +
            f"\n\n회사 정보 검색(RAG) 결과:\n{rag}\n\n"
            "RAG 결과로 판단할 수 없으면 웹 검색으로 공식 출처를 확인하세요. 추측하지 마세요.\n"
            "판단: met(충족 근거가 분명함) / unmet(충족하지 못한다는 근거가 분명함) / unclear(근거가 없거나 모호함).\n"
            'JSON 한 줄만 출력: {"status": "met|unmet|unclear", "evidence": "한두 문장", "sources": ["rag:기록ID 또는 URL"]}'
        )

    def resolve(self, condition: ParticipationCondition) -> ParticipationCondition | None:
        key = _key(condition)
        cached = self._load_cache().get(key)
        if cached and date.fromisoformat(cached["checked_on"]) >= self.today - timedelta(days=self.cache_days):
            self.log.append({"step": "cache", "condition": condition.label, "status": cached["status"]})
            return condition.model_copy(update={"status": cached["status"], "basis": cached["basis"], "source": cached["source"]})
        hits = self._rag_hits(condition)
        self.log.append({"step": "rag", "condition": condition.label, "hits": [h["id"] for h in hits]})
        if self._web is None:  # 판단할 모델이 없으면 RAG 후보만 근거에 덧붙이고 상태는 그대로(보류)
            if hits:
                return condition.model_copy(update={"basis": f"{condition.basis} · 회사 자료 후보: {', '.join(h['id'] for h in hits[:3])}(담당자 확인)"})
            return None
        try:
            out = self._web(self._prompt(condition, hits), self.domains)
        except Exception as exc:  # noqa: BLE001
            self.log.append({"step": "web", "condition": condition.label, "status": f"실패: {type(exc).__name__}"})
            return None
        text, cited = out[0], out[1]
        usage = out[2] if len(out) > 2 else None
        cost = None
        if usage:
            cost = estimate_cost(usage, self.pricing)
            self.cost_usd = round(self.cost_usd + cost, 6)
            record_cost({"at": datetime.now().isoformat(timespec="seconds"), "condition": condition.label,
                         **usage, "cost_usd": cost})
        match = re.search(r"\{.*\}", text, re.S)
        try:
            answer = json.loads(match.group(0)) if match else {}
        except ValueError:
            answer = {}
        rag_ids = {h["id"] for h in hits}
        claimed = [str(s) for s in answer.get("sources") or []]
        urls = [u for u in dict.fromkeys(cited + [s for s in claimed if s.startswith("http")]) if _domain_ok(u, self.domains)]
        rag_used = [s[4:] for s in claimed if s.startswith("rag:") and s[4:] in rag_ids]
        status = {"met": "충족", "unmet": "미충족"}.get(answer.get("status"))
        self.log.append({"step": "web", "condition": condition.label, "answer": answer.get("status"), "urls": urls, "rag": rag_used,
                         **({"cost_usd": cost, "web_search_calls": usage.get("web_search_calls", 0)} if usage else {})})
        if not status or not (urls or rag_used):
            return None  # 모호하거나 출처 없음 → 보류(담당자 확인 필요)
        source = "웹 검색: " + ", ".join(urlparse(u).hostname or u for u in urls[:2]) if urls else f"회사 자료 RAG: {', '.join(rag_used)}"
        basis = f"{answer.get('evidence', '').strip()} ({', '.join(urls[:2]) or ', '.join(rag_used)})"
        self._save(key, {"condition": condition.label, "status": status, "basis": basis, "source": source,
                         "urls": urls, "rag": rag_used, "checked_on": self.today.isoformat()})
        return condition.model_copy(update={"status": status, "basis": basis, "source": source})
