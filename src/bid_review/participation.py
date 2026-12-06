"""공고별 참가 조건 판정 (config/participation.yaml).

공고문의 참가자격 조항에서 실제 조건만 뽑아 규칙별로 묶고(중복 제거), 법적 필수 / 기간 안에 확보 가능 / 참고로
나눈 뒤 회사 정보(기본 회사 자료 + 나라장터 자동 수집 + 과거 실적 추정)와 대조한다.

판정:
- 법적 필수 조건이 하나라도 미충족 → No-Go
- 법적 필수 조건 중 회사 정보로 판단할 수 없는 것이 있음 → 보류 (무엇을 확인해야 하는지 명시)
- 법적 필수는 모두 충족, 기간 안에 확보할 조건이 남음 → 조건부 Go
- 모두 충족 → Go
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import ParticipationCondition, ParticipationResult, RFPAnalysisResult
from .settings import load_config

CATEGORY_LABELS = {"legal": "법적 필수", "securable": "기간 안에 확보 가능", "reference": "참고"}
MET, UNMET, MISSING, PENDING, PREPARE, REFERENCE = "충족", "미충족", "정보 없음", "확보 필요", "제출 준비", "참고"
SOURCE_LABELS = {"g2b_api": "나라장터 조회", "inferred_from_awards": "과거 낙찰 실적 추정", "company": "회사 자료",
                 "facts": "회사 규모 설정(config/participation.yaml)", "notice": "공고 금액"}
REGIONS = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충청북", "충남", "충청남",
           "전북", "전라북", "전남", "전라남", "경북", "경상북", "경남", "경상남", "제주")
WORST = {UNMET: 3, MISSING: 2, PENDING: 1, PREPARE: 0, MET: 0, REFERENCE: -1}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip(" -·*ㅇ○◇□")


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "")


def load_profile(path: str | Path | None) -> dict[str, Any]:
    if not path or not Path(path).is_file():
        return {}
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def company_facts(profile: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """판정에 쓰는 회사 사실. qualifications는 company_refresh가 만든다."""
    q = profile.get("qualifications") or {}
    revenues = [r for r in profile.get("records", []) if r.get("revenue_krw") and "누적" not in str(r.get("financial_basis") or "")]
    revenue = max((int(r["revenue_krw"]) for r in revenues), default=None)
    return {**(config.get("company_facts") or {}), "qualifications": q, "records": profile.get("records", []),
            "revenue_krw": revenue}


# --- 1) 조건 뽑기 --------------------------------------------------------------------------------

def _in_scope(section: str, sections: list[str]) -> bool:
    return any(word in (section or "") for word in sections)


def _rule_for(text: str, rules: list[dict]) -> dict | None:
    return next((rule for rule in rules if any(re.search(p, text) for p in rule["patterns"])), None)


_BULLET = re.compile(r"\s(?=(?:ㅇ|○|◦|❍|∘|▪|•|※|-\s|\d{1,2}\)\s|[가-하]\.\s|\(\d{1,2}\)\s))")


def _split_bullets(text: str) -> list[str]:
    """공고문 참가자격 절이 한 덩어리로 읽힌 경우 글머리표(ㅇ, -, 1), 가. 등) 단위로 나눠 조건마다 따로 판정한다."""
    parts = [p.strip(" ㅇ○◦❍∘▪•-") for p in _BULLET.split(text)]
    return [p for p in parts if len(p) >= 6] or [text]


def extract_conditions(rfp: RFPAnalysisResult, config: dict[str, Any],
                       notice: RFPAnalysisResult | None = None) -> tuple[list[dict], int]:
    """참가자격 절 문장을 규칙별로 묶는다. 반환: (조건 묶음, 조건이 아니라 버린 문장 수).
    입찰공고문 분석(notice)이 있고 그 안에 참가자격 절이 있으면 공고문 문장만 쓴다(참가자격의 원본은 공고문)."""
    sections = config["qualification_sections"]
    notice_items = [i for i in (notice.eligibility_requirements if notice else []) if _in_scope(i.evidence.section, sections)]
    if notice_items:
        for item in notice_items:
            item.evidence.source_document = "notice_pdf"
        items = notice.eligibility_requirements
    else:
        items = rfp.eligibility_requirements
    scoped = [item for item in items if _in_scope(item.evidence.section, sections)]
    if not scoped:  # 절 이름을 못 읽었으면 규칙에 걸리는 문장만 쓴다
        scoped = [item for item in items if _rule_for(_clean(item.details or item.name), config["rules"])]
    dropped = len(items) - len(scoped)
    groups: dict[str, dict] = {}
    seen: set[str] = set()
    pieces = [(item, piece) for item in scoped for piece in _split_bullets(_clean(item.details or item.name))]
    for item, text in pieces:
        key = _norm(text)
        if len(key) < 4 or key in seen or any(key in other for other in seen):
            continue
        seen.add(key)
        rule = _rule_for(text, config["rules"])
        if rule is None:
            rule_id = "reference"
            rule = {"id": rule_id, "category": "reference", "label": "기타 안내"}
        group = groups.setdefault(rule["id"], {"rule": rule, "texts": [], "pages": [], "documents": set()})
        group["texts"].append(text)
        if item.evidence.pdf_page:
            group["pages"].append(item.evidence.pdf_page)
        group["documents"].add(item.evidence.source_document or "rfp_pdf")
    return list(groups.values()), dropped


# --- 2) 회사 정보와 대조 ----------------------------------------------------------------------------

def _amount(text: str) -> int | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(조|천억|억)", text)
    if not match:
        return None
    unit = {"조": 10**12, "천억": 10**11, "억": 10**8}[match.group(2)]
    return int(float(match.group(1)) * unit)


def _required_amount(text: str) -> int | None:
    """실적 요구 금액: '○○억 원 이상'처럼 '이상' 바로 앞 금액. 없으면 None(첫 금액을 쓰지 않는다)."""
    found = re.findall(r"(\d+(?:\.\d+)?\s*(?:조|천억|억))\s*원?\s*이상", text)
    return max((_amount(f) for f in found), default=None) if found else None


def _industry(texts: list[str], facts: dict) -> tuple[str, str, str]:
    q = facts["qualifications"]
    joined = re.sub(r"운전\s*면허증?", "", " ".join(texts))
    if not re.search(r"업종|사업자|면허|공사업|엔지니어링", joined):
        return REFERENCE, "업종·면허 조건이 아닌 문장", ""
    codes = set(re.findall(r"(?:업종\s*코드\s*:?\s*|\(|\[|:\s*)(\d{4})(?=\D|$)", joined))
    industries = q.get("industries") or []
    if industries:
        valid = [i for i in industries if i.get("valid")]
        if codes:  # 공고가 업종코드를 적었으면 그 코드만 인정한다(소프트웨어사업자라도 1426 ≠ 1468)
            hit = next((i for i in valid if i.get("code") in codes), None)
        else:      # 코드가 없으면 업종 이름 전체(괄호 안 세부 업종 포함)가 공고 문장에 있어야 한다
            hit = next((i for i in valid if _norm(i["name"]) and _norm(i["name"]) in _norm(joined)), None)
        if hit:
            return MET, f"나라장터 등록 업종 '{hit['name']}'", "g2b_api"
        names = ", ".join(i["name"] for i in valid) or "없음"
        if codes:  # 공고가 업종코드를 적었는데 그 코드로 등록돼 있지 않으면 분명한 미충족
            return UNMET, f"공고 요구 업종코드 {', '.join(sorted(codes))}가 나라장터 등록 업종({names})에 없음", "g2b_api"
        if "소프트웨어" in joined and any("소프트웨어사업자" in i["name"] for i in valid):
            return MET, "나라장터 등록 업종에 소프트웨어사업자 있음(공고가 세부 업종을 적지 않음)", "g2b_api"
        # 코드 없이 이름만 적은 경우 표기가 달라 못 맞춘 것일 수 있다 → 미충족으로 단정하지 않고 확인
        return MISSING, f"공고 문장의 업종 이름을 나라장터 등록 업종({names})과 맞추지 못함", "g2b_api"
    sw = q.get("sw_business")
    if sw and ("소프트웨어" in joined or "1468" in codes):
        return MET, f"소프트웨어사업자 — {sw.get('detail', '')}", sw.get("source", "inferred_from_awards")
    return MISSING, "회사 등록 업종 정보 없음(나라장터 업체정보 조회 필요)", ""


def _firm_size(text: str, facts: dict, budget: int | None, large_firm_min: int) -> tuple[str, str, str]:
    if re.search(r"중견기업[^.]{0,60}(참여|입찰)[^.]{0,30}(할\s*수\s*없|제한|불가)", text) and not facts.get("sme"):
        return UNMET, "대기업·중견기업 참여 제한 사업인데 회사는 중소기업이 아님", "facts"
    if re.search(r"중소기업(자)?만|중소기업(자)?로\s*제한|중소기업자에\s*한|중소기업자로서"
                 r"|중[·ㆍ]?\s*소기업[^.]{0,120}(으로서|로서)[^.]{0,120}(소지|발급받은|보유)한?\s*(업체|자)", text):
        if facts.get("sme") is None:
            return MISSING, "중소기업 여부 정보 없음", ""
        return (MET, "중소기업", "facts") if facts["sme"] else \
            (UNMET, "중소기업만 참여할 수 있는데 회사는 중소기업이 아님(중소기업확인서 발급 불가)", "facts")
    mutual = None
    if "상호출자제한" in text:
        flag = facts.get("mutual_investment_restricted")
        if flag is None:
            return MISSING, "상호출자제한기업집단 소속 여부 정보 없음", ""
        if flag:
            return UNMET, "상호출자제한기업집단 소속", "facts"
        mutual = (MET, "상호출자제한기업집단 소속 아님", "facts")  # 같은 문장의 매출 기준도 이어서 본다
    # 매출 기준은 '매출(액)' 바로 뒤의 금액이다. 같은 문장의 사업금액(예: 40억원 이상 80억원 미만)과 섞지 않는다.
    after_revenue = re.search(r"매출(?:액)?[^.。]{0,12}?(\d+(?:\.\d+)?\s*(?:조|천억|억))", text)
    threshold = _amount(after_revenue.group(1)) if after_revenue else None
    if threshold:
        revenue = facts.get("revenue_krw")
        if revenue is None:
            return MISSING, "회사 매출액 정보 없음", ""
        shown = f"회사 매출 {revenue / 10**8:,.0f}억 원"
        return (UNMET, f"{shown} ≥ 제한 기준 {threshold / 10**8:,.0f}억 원", "company") if revenue >= threshold \
            else (MET, f"{shown} < 제한 기준 {threshold / 10**8:,.0f}억 원", "company")
    if mutual:
        return mutual
    if re.search(r"참여할\s*수\s*있|참여를\s*허용|참여가\s*가능|예외", text):
        return MET, "공고가 대기업 참여를 허용함", "notice"
    if not re.search(r"대기업|중견|제한|할\s*수\s*없|불가|만\s*(참여|입찰)", text):
        return REFERENCE, "법·지침 안내(제한 내용 없음)", ""
    band = re.search(r"(\d+(?:\.\d+)?\s*(?:억|천만))\s*원?\s*미만(?:인|의)?\s*(?:사업|용역)", text)
    if band and re.search(r"중소|대기업|제48조", text) and not facts.get("sme"):
        upper = _amount(band.group(1))
        if upper and upper <= large_firm_min:
            return UNMET, (f"공고가 '{band.group(1)} 미만 사업'으로 대기업 참여 제한 구간임을 밝힘 — 중소기업이 아닌 회사는 "
                           f"{large_firm_min / 10**8:,.0f}억 원 미만 사업에 참여할 수 없음(SW진흥법 제48조)"), "notice"
    if budget is None:
        return MISSING, "사업금액을 몰라 대기업 참여 하한을 판단할 수 없음", ""
    if facts.get("sme"):
        return MET, "중소기업이라 대기업 참여 제한 대상 아님", "facts"
    if budget >= large_firm_min:
        return MET, f"사업금액 {budget / 10**8:,.1f}억 원 ≥ 대기업 참여 하한 {large_firm_min / 10**8:,.0f}억 원", "notice"
    return UNMET, (f"대기업 참여 제한 사업: 사업금액 {budget / 10**8:,.1f}억 원이 중소기업이 아닌 회사의 참여 하한 "
                   f"{large_firm_min / 10**8:,.0f}억 원(SW진흥법 제48조)보다 작음"), "notice"


def _g2b_registration(facts: dict) -> tuple[str, str, str]:
    reg = facts["qualifications"].get("g2b_registration")
    if not reg:
        return MISSING, "나라장터 조달업체 등록 정보 없음(나라장터 업체정보 조회 필요)", ""
    if reg.get("status") == "확인":
        return MET, f"나라장터 조달업체 등록 확인(등록일 {str(reg.get('detail', ''))[:10]})", reg.get("source", "g2b_api")
    return UNMET, "나라장터 조달업체 등록 기록 없음", reg.get("source", "g2b_api")


def _disqualification(facts: dict) -> tuple[str, str, str]:
    sanction = facts["qualifications"].get("sanction")
    if not sanction:
        return MISSING, "부정당제재 여부 정보 없음(나라장터 업체정보 조회 필요)", ""
    if sanction["status"] == "제한 중":
        return UNMET, f"부정당제재로 입찰참가자격 제한 중({sanction.get('detail', '')})", "g2b_api"
    return MET, f"나라장터 부정당제재 기록 없음({sanction.get('detail', '')}). 조세포탈 등 나머지 결격 사유는 서약서로 확인", "g2b_api"


def _region(texts: list[str], facts: dict) -> tuple[str, str, str]:
    # 시·도 이름과 '○○시·○○군·○○구'를 함께 본다(예: '과천시에 주된 영업소').
    wanted = sorted({r for t in texts for r in REGIONS if r in t}
                    | {m for t in texts for m in re.findall(r"([가-힣]{2,4}(?:시|군|구))(?:에|에서|내|소재|관내)", t)
                       if m not in ("공고시", "입찰시", "제출시", "계약시")})
    region = (facts["qualifications"].get("region") or {}).get("value") or facts.get("region")
    if not wanted:
        return REFERENCE, "지역 이름을 찾지 못함", ""
    if not region:
        return MISSING, f"회사 소재지 정보 없음(요구 지역: {', '.join(wanted)})", ""
    return (MET, f"회사 소재지 {region}", "g2b_api") if any(r in region for r in wanted) \
        else (UNMET, f"회사 소재지 {region} — 요구 지역 {', '.join(wanted)}", "g2b_api")


def _performance(texts: list[str], facts: dict) -> tuple[str, str, str]:
    awards = facts["qualifications"].get("recent_awards")
    if not awards:
        return MISSING, "회사 과거 실적 정보 없음", ""
    needed = max(filter(None, (_required_amount(t) for t in texts)), default=None)
    have = awards.get("max_amount_krw") or 0
    detail = f"최근 낙찰 {awards['count']}건, 최대 {have / 10**8:,.0f}억 원"
    if needed and have < needed:
        return MISSING, f"{detail} — 요구 실적 {needed / 10**8:,.0f}억 원 이상은 실적증명서로 확인 필요", "inferred_from_awards"
    return MET, detail, "inferred_from_awards"


def _certification(texts: list[str], facts: dict) -> tuple[str, str, str]:
    joined = _norm(" ".join(texts))
    for record in facts["records"]:
        words = [w for w in record.get("keywords", []) if len(w) >= 3 and ("인증" in w or "확인" in w)]
        if any(_norm(w) in joined for w in words):
            return MET, f"회사 자료: {record.get('title')}", "company"
    return MISSING, "요구 인증·확인서를 회사 자료에서 찾지 못함", ""


def judge(group: dict, facts: dict, budget: int | None, large_firm_min: int) -> ParticipationCondition:
    rule, texts = group["rule"], group["texts"]
    category = rule["category"]
    status, basis, source = REFERENCE, "", ""
    if category == "securable":
        def mandatory(t: str) -> bool:  # 의무 표현이 있고, '구성하는 경우'처럼 조건부가 아닌 문장
            return any(re.search(p, t) for p in rule["required_patterns"]) and \
                not any(re.search(p, t) for p in rule.get("conditional_patterns", []))
        if rule.get("required_patterns") and not any(mandatory(t) for t in texts):
            category, status, basis = "reference", REFERENCE, "허용(선택) 조건 — 필요하면 활용"
        else:
            status = PENDING if rule.get("blocks", True) else PREPARE
            basis = rule.get("action", "")
    elif category == "legal":
        rid = rule["id"]
        if rid == "industry_registration":
            status, basis, source = _industry(texts, facts)
        elif rid == "firm_size":
            results = [r for r in (_firm_size(t, facts, budget, large_firm_min) for t in texts) if r[0] != REFERENCE] \
                or [(REFERENCE, "법·지침 안내(제한 내용 없음)", "")]
            status, _, source = max(results, key=lambda r: WORST.get(r[0], 0))
            basis = " / ".join(dict.fromkeys(r[1] for r in results if r[0] == status))  # 같은 판정의 이유를 모두 적는다
        elif rid == "g2b_registration":
            status, basis, source = _g2b_registration(facts)
        elif rid == "disqualification":
            status, basis, source = _disqualification(facts)
        elif rid == "region":
            status, basis, source = _region(texts, facts)
        elif rid == "past_performance":
            status, basis, source = _performance(texts, facts)
        elif rid == "certification":
            status, basis, source = _certification(texts, facts)
        else:
            status, basis = MISSING, "판정 규칙 없음"
        if status == REFERENCE:
            category = "reference"
    return ParticipationCondition(
        id=rule["id"], label=rule["label"], category=CATEGORY_LABELS[category], status=status, basis=basis,
        source=SOURCE_LABELS.get(source, ""), texts=texts[:5], pages=sorted(set(group["pages"]))[:5],
        documents=sorted(group["documents"]),
    )


# --- 3) 판정 ---------------------------------------------------------------------------------------

def evaluate(rfp: RFPAnalysisResult, profile: dict[str, Any], *, budget: int | None, large_firm_min: int = 4_000_000_000,
             config: dict[str, Any] | None = None, resolver=None,
             notice: RFPAnalysisResult | None = None) -> ParticipationResult:
    """resolver: evidence_search.EvidenceResolver. 정보 없음인 법적 필수 조건을 RAG·웹 검색으로 확인한다.
    notice: 입찰공고문 분석 결과(LangGraph State notice_pdf_analysis). 있으면 공고문 참가자격 절을 쓴다."""
    config = config or load_config("participation")
    groups, dropped = extract_conditions(rfp, config, notice)
    facts = company_facts(profile, config)
    conditions = [judge(group, facts, budget, large_firm_min) for group in groups]
    if resolver is not None:
        unresolved = [i for i, c in enumerate(conditions) if c.category == "법적 필수" and c.status == MISSING]
        for index in unresolved[:resolver.max_conditions]:
            updated = resolver.resolve(conditions[index])
            if updated is not None:
                conditions[index] = updated
    order = {"법적 필수": 0, "기간 안에 확보 가능": 1, "참고": 2}
    conditions.sort(key=lambda c: (order[c.category], -WORST[c.status]))
    legal = [c for c in conditions if c.category == "법적 필수"]
    unmet = [c.label for c in legal if c.status == UNMET]
    missing = [c.label for c in legal if c.status == MISSING]
    pending = [c.label for c in conditions if c.status == PENDING]
    if not legal and not pending:
        decision, summary = "보류", "입찰공고문 참가자격 조항을 찾지 못했습니다."
        missing = ["입찰공고문 참가자격 조항"]
    elif unmet:
        decision, summary = "No-Go", f"법적 필수 조건 미충족: {', '.join(unmet)}"
    elif missing:
        decision, summary = "보류", f"법적 필수 조건을 회사 정보·검색으로 확인할 수 없음(담당자 확인 필요): {', '.join(missing)}"
    elif pending:
        decision, summary = "조건부 Go", f"법적 필수 조건 충족. 마감 전까지 확보할 조건: {', '.join(pending)}"
    else:
        decision, summary = "Go", "법적 필수 조건을 모두 충족했고 추가로 확보할 조건이 없습니다."
    return ParticipationResult(decision=decision, summary=summary, conditions=conditions, unmet=unmet,
                               missing=missing, pending=pending, dropped_sentences=dropped,
                               search_log=list(getattr(resolver, "log", []) or []),
                               search_cost_usd=float(getattr(resolver, "cost_usd", 0.0) or 0.0))
