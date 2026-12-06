"""회사 정보 자동 갱신: 나라장터 업체정보 자동 수집 + 회사 과거 실적(낙찰)으로 자격 추정.

공고를 수집할 때(force)와 검토를 시작할 때(오래됐으면) 실행한다. 결과는 담당자가 관리하는 기본 회사 자료
(config/settings.yaml company_profile_file)에 자동 기록을 덧붙인 생성 파일(company_generated_file)로 쓰고,
검토는 이 생성 파일을 회사 정보로 쓴다. 기본 회사 자료 원본은 바꾸지 않는다.

출처 등급(evidence_level):
- g2b_api: 나라장터 사용자정보서비스(조달업체 기본정보·업종·부정당제재) 조회값
- inferred_from_awards: 회사 과거 실적(나라장터 낙찰)으로 추정한 자격. 낙찰받았다면 그 시점에 입찰참가자격이 있었다.
네트워크·키가 없으면 나라장터 조회는 건너뛰고(이전 조회 결과 유지), 낙찰 기반 추정은 저장된 낙찰 데이터로 계속한다.
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import requests
from dotenv import dotenv_values

from .settings import PROJECT_ROOT, load_settings

USR_INFO = "https://apis.data.go.kr/1230000/ao/UsrInfoService02"
AWARDS_API = "https://apis.data.go.kr/1230000/as/ScsbidInfoService/getScsbidListSttusServcPPSSrch"
AUTO_PREFIXES = ("AUTO-G2B-", "AUTO-AWD-")
# 낙찰 기반 추정은 최근 실적일수록 믿을 만하다. 이 기간 안의 낙찰만 자격 추정에 쓴다.
RECENT_MONTHS = 24


def _path(key: str, default: str) -> Path:
    value = Path(load_settings().get(key) or default)
    return value if value.is_absolute() else PROJECT_ROOT / value


def manual_profile_path() -> Path:
    return _path("company_profile_file", "data/company/company")


def generated_profile_path() -> Path:
    return _path("company_generated_file", "outputs/company/company_profile.json")


def _service_key() -> str:
    env = {**dotenv_values(PROJECT_ROOT / ".env"), **os.environ}
    return env.get("G2B_SERVICE_KEY") or env.get("G2B_BID_NOTICE_KEY") or ""


def _items(payload: dict) -> list[dict]:
    body = (payload.get("response") or {}).get("body") or {}
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    return [items] if isinstance(items, dict) else list(items)


def _ok(payload: dict) -> bool:
    header = (payload.get("response") or {}).get("header") or {}
    return str(header.get("resultCode", "00")) in {"00", "0"}


def _call(session, url: str, params: dict) -> tuple[bool, list[dict]]:
    payload = session.get(url, params=params, timeout=60).json()
    return _ok(payload), _items(payload)


def _first(item: dict, *needles: str) -> str:
    """응답 키 이름이 문서마다 달라서, 키에 들어 있는 단어로 값을 찾는다."""
    for key, value in item.items():
        lower = key.lower()
        if value not in (None, "") and all(n in lower for n in needles):
            return str(value).strip()
    return ""


def fetch_g2b_company(session, key: str, bizno: str) -> dict[str, Any]:
    """조달업체 기본정보·업종·부정당제재를 사업자등록번호로 조회한다. inqryDiv=3(사업자번호), 안 되면 2."""
    result: dict[str, Any] = {"basic": None, "industries": [], "sanctions": [], "sanction_checked": False, "errors": []}
    # 조회구분(inqryDiv)은 오퍼레이션마다 다르다(조달청 사용자정보서비스 명세):
    #   기본정보 3 = 사업자등록번호 / 업종정보 1 = 사업자등록번호 / 부정당제재 1 = 사업자등록번호 (2·3은 날짜 기준 조회)
    for operation, slot, inqry_div in (("getPrcrmntCorpBasicInfo02", "basic", "3"),
                                       ("getPrcrmntCorpIndstrytyInfo02", "industries", "1"),
                                       ("getUnptRsttCorpInfo02", "sanctions", "1")):
        for _ in (1,):
            params = {"serviceKey": key, "type": "json", "numOfRows": 100, "pageNo": 1, "inqryDiv": inqry_div, "bizno": bizno}
            try:
                payload = session.get(f"{USR_INFO}/{operation}", params=params, timeout=60).json()
            except (requests.RequestException, ValueError) as exc:
                result["errors"].append(f"{operation}: {type(exc).__name__}")
                break
            ok, items = _ok(payload), _items(payload)
            if not ok:
                header = (payload.get("response") or {}).get("header") or {}
                result["errors"].append(f"{operation}: 오류 {header.get('resultCode')} {header.get('resultMsg') or ''}".strip())
                break
            # 사업자번호 필터가 무시된 응답(다른 업체 목록)은 쓰지 않는다.
            mine = [item for item in items if not _first(item, "bizno") or _first(item, "bizno").replace("-", "") == bizno]
            if items and not mine:  # 사업자번호 필터가 무시됨 → "제재 없음"으로 읽지 않는다
                result["errors"].append(f"{operation}: 사업자번호 필터가 적용되지 않은 응답")
                break
            if slot == "basic":
                result["basic"] = mine[0] if mine else None
            elif slot == "industries":
                result["industries"] = mine
            else:
                result["sanctions"] = mine
                result["sanction_checked"] = True
            break
    return result


def _month_range(start: date, end: date) -> list[tuple[int, int]]:
    months, (y, m) = [], (start.year, start.month)
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def fetch_recent_awards(session, key: str, bizno: str, since: date, today: date, cache_dir: Path) -> tuple[list[dict], list[str]]:
    """since 이후 달의 낙찰을 사업자번호로 받는다. 지난 달은 한 번만 받아 캐시하고, 이번 달은 매번 새로 받는다."""
    awards, errors = [], []
    cache_dir.mkdir(parents=True, exist_ok=True)
    for y, m in _month_range(since, today):
        cached = cache_dir / f"{y}{m:02d}.json"
        current = (y, m) == (today.year, today.month)
        if cached.is_file() and not current:
            awards += json.loads(cached.read_text(encoding="utf-8"))
            continue
        last = today.day if current else 28 if m == 2 else 30 if m in (4, 6, 9, 11) else 31
        month_hits, page = [], 1
        try:
            while True:
                params = {"serviceKey": key, "type": "json", "numOfRows": 999, "pageNo": page, "inqryDiv": "1",
                          "inqryBgnDt": f"{y}{m:02d}010000", "inqryEndDt": f"{y}{m:02d}{last:02d}2359", "bidwinnrBizno": bizno}
                payload = session.get(AWARDS_API, params=params, timeout=90).json()
                items = _items(payload)
                month_hits += [i for i in items if str(i.get("bidwinnrBizno", "")).replace("-", "") == bizno]
                total = int(((payload.get("response") or {}).get("body") or {}).get("totalCount") or 0)
                if page * 999 >= total or page >= 30:
                    break
                page += 1
        except (requests.RequestException, ValueError) as exc:
            errors.append(f"낙찰 {y}{m:02d}: {type(exc).__name__}")
            continue
        cached.write_text(json.dumps(month_hits, ensure_ascii=False), encoding="utf-8")
        awards += month_hits
    return awards, errors


def _stored_awards(bizno: str) -> list[dict]:
    path = PROJECT_ROOT / (load_settings().get("company_awards_file") or "data/market/itcen_group_awards_3y.json")
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [a for a in data.get("awards", []) if str(a.get("bidwinnrBizno", "")).replace("-", "") == bizno]


def _award_date(award: dict) -> date | None:
    raw = (award.get("fnlSucsfDate") or award.get("rlOpengDt") or "")[:10]
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        return None


def _record(rid: str, title: str, keywords: list[str], excerpt: str, level: str, document: str, **extra) -> dict:
    return {"id": rid, "type": "참가자격", "title": title, "keywords": keywords, "document": document,
            "section": "자동 갱신", "excerpt": excerpt, "evidence_level": level, "verification_required": None, **extra}


QUALIFICATION_KEYWORDS = ["나라장터", "경쟁입찰참가자격", "입찰참가자격", "입찰 참가자격", "조달청", "등록"]
SW_KEYWORDS = ["소프트웨어사업자", "소프트웨어 사업자", "SW사업자", "소프트웨어산업", "소프트웨어 진흥법", "신고"]


SW_NAMES = ("아이티센엔텍", "쌍용정보통신")


def load_sw_registry(path: Path) -> dict | None:
    """정보통신산업진흥원 SW산업정보종합시스템 사업자정보DB(CSV, 연 1회 갱신)에서 회사를 찾는다.

    공공데이터포털 파일데이터 15052274를 내려받아 company_sw_registry_file 위치에 두면 쓴다(API는 없다).
    """
    if not path.is_file():
        return None
    import csv  # noqa: PLC0415
    for encoding in ("utf-8-sig", "cp949"):
        try:
            rows = list(csv.DictReader(path.read_text(encoding=encoding).splitlines()))
            break
        except UnicodeDecodeError:
            continue
    else:
        return None
    for row in rows:
        name = row.get("회사명") or row.get("COMP_NM") or ""
        if any(n in name for n in SW_NAMES):
            return {"name": name, "year": row.get("재무현황연도") or row.get("JAEMU_YY") or "", "file": path.name}
    return {"name": None, "year": None, "file": path.name}


def build_auto_records(g2b: dict | None, awards: list[dict], today: date, sw_registry: dict | None = None) -> tuple[list[dict], dict]:
    """자동 기록과 판정용 자격 요약(qualifications)을 만든다."""
    records: list[dict] = []
    qualifications: dict[str, Any] = {}
    if g2b and g2b.get("basic"):
        registered = _first(g2b["basic"], "rgst", "dt") or _first(g2b["basic"], "rgst")
        records.append(_record("AUTO-G2B-001", "나라장터 조달업체 등록(경쟁입찰참가자격 등록)", QUALIFICATION_KEYWORDS,
                               f"나라장터 사용자정보서비스에 조달업체로 등록되어 있음{f' (등록일시 {registered})' if registered else ''}.",
                               "g2b_api", "조달청 나라장터 사용자정보서비스 조달업체 기본정보"))
        qualifications["g2b_registration"] = {"status": "확인", "source": "g2b_api", "detail": registered}
        region = _first(g2b["basic"], "rgn", "nm") or _first(g2b["basic"], "adrs")
        if region:
            qualifications["region"] = {"value": region, "source": "g2b_api"}
    for index, item in enumerate((g2b or {}).get("industries", []), start=1):
        name = _first(item, "indstryty", "nm") or _first(item, "nm")
        if not name:
            continue
        state = _first(item, "stats") or _first(item, "stts")
        expires = _first(item, "exprt") or _first(item, "vld")
        valid = not any(word in state for word in ("말소", "취소", "정지", "만료"))
        words = [name, *[part for part in name.replace("(", " ").replace(")", " ").split() if len(part) >= 2], "업종", "등록"]
        if "소프트웨어" in name:
            words += SW_KEYWORDS
        records.append(_record(f"AUTO-G2B-{100 + index:03d}", f"나라장터 등록 업종: {name}", words,
                               f"나라장터 업종 등록: {name}{f' · 상태 {state}' if state else ''}{f' · 유효기간 {expires}' if expires else ''}.",
                               "g2b_api", "조달청 나라장터 사용자정보서비스 조달업체 업종정보",
                               explicitly_not_supported=not valid))
        code = _first(item, "indstryty", "cd") or _first(item, "cd")
        qualifications.setdefault("industries", []).append({"name": name, "code": code, "valid": valid, "state": state, "expires": expires})
    if g2b and g2b.get("sanction_checked"):
        active = [s for s in g2b.get("sanctions", [])
                  if (not _first(s, "end") or _first(s, "end")[:10] >= today.isoformat())
                  and not any(w in _first(s, "progrs") for w in ("해제", "취소", "종료", "효력정지"))]
        if active:
            period = f"{_first(active[0], 'bgn')} ~ {_first(active[0], 'end')}".strip(" ~")
            records.append(_record("AUTO-G2B-900", "부정당업자 입찰참가자격 제한 중", ["부정당", "제재", "입찰참가자격 제한", "참가제한"],
                                   f"나라장터 부정당제재 조회에서 제한 기간 중으로 확인됨 ({period}).", "g2b_api",
                                   "조달청 나라장터 사용자정보서비스 부정당제재업체정보", explicitly_not_supported=True))
            qualifications["sanction"] = {"status": "제한 중", "source": "g2b_api", "detail": period}
        else:
            records.append(_record("AUTO-G2B-900", "부정당업자 입찰참가자격 제한 없음", ["부정당", "제재", "입찰참가자격 제한", "참가제한", "제한 없음"],
                                   f"나라장터 부정당제재 조회({today.isoformat()})에서 현재 제한 기록이 없음.", "g2b_api",
                                   "조달청 나라장터 사용자정보서비스 부정당제재업체정보"))
            qualifications["sanction"] = {"status": "없음", "source": "g2b_api", "detail": today.isoformat()}

    # 나라장터 등록 업종에 소프트웨어사업자가 정상으로 있으면 SW사업자 신고가 확인된 것이다(별도 CSV 불필요).
    sw_industries = [i["name"] for i in qualifications.get("industries", []) if "소프트웨어사업자" in i["name"] and i["valid"]]
    if sw_industries:
        qualifications["sw_business"] = {"status": "확인", "source": "g2b_api", "detail": ", ".join(sw_industries)}
    if sw_registry and sw_registry.get("name") and "sw_business" not in qualifications:
        year_note = f" (재무현황연도 {sw_registry['year']})" if sw_registry.get("year") else ""
        records.append(_record("AUTO-SWR-001", "소프트웨어사업자 신고(SW산업정보종합시스템 사업자 목록)", SW_KEYWORDS,
                               f"SW산업정보종합시스템 사업자 목록({sw_registry['file']})에 '{sw_registry['name']}'이 있음"
                               f"{year_note}.",
                               "swit_registry", "정보통신산업진흥원 SW산업정보종합시스템 사업자정보DB"))
        qualifications["sw_business"] = {"status": "확인", "source": "swit_registry",
                                         "detail": f"SW사업자 목록 등재({sw_registry['file']})"}
    cutoff = today - timedelta(days=RECENT_MONTHS * 31)
    recent = sorted((a for a in awards if (_award_date(a) or date.min) >= cutoff), key=lambda a: _award_date(a) or date.min, reverse=True)
    unique = {f"{a.get('bidNtceNo')}-{a.get('bidNtceOrd')}": a for a in recent}
    recent = list(unique.values())
    if recent:
        latest = recent[0]
        amounts = [int(float(a.get("sucsfbidAmt") or 0)) for a in recent]
        summary = (f"최근 {RECENT_MONTHS}개월 나라장터 낙찰 {len(recent)}건, 최근 낙찰 {latest.get('fnlSucsfDate')} "
                   f"'{(latest.get('bidNtceNm') or '')[:40]}'")
        if "g2b_registration" not in qualifications:
            records.append(_record("AUTO-AWD-001", "나라장터 경쟁입찰참가자격 등록(낙찰 실적 기반 추정)", QUALIFICATION_KEYWORDS,
                                   f"{summary}. 낙찰받으려면 경쟁입찰참가자격 등록이 필요하므로 등록된 것으로 추정.",
                                   "inferred_from_awards", "회사 과거 실적(나라장터 낙찰정보)"))
            qualifications["g2b_registration"] = {"status": "추정", "source": "inferred_from_awards", "detail": summary}
        records.append(_record("AUTO-AWD-002", "소프트웨어사업자 신고(낙찰 실적 기반 추정)", SW_KEYWORDS,
                               f"{summary}. 공공 SW 용역을 낙찰받았으므로 소프트웨어사업자 신고가 유지된 것으로 추정.",
                               "inferred_from_awards", "회사 과거 실적(나라장터 낙찰정보)"))
        qualifications.setdefault("sw_business", {"status": "추정", "source": "inferred_from_awards", "detail": summary})
        records.append(_record("AUTO-AWD-003", f"공공 SW 사업 낙찰 실적 {len(recent)}건", ["실적", "수행실적", "유사실적", "공공", "낙찰"],
                               f"{summary}. 최대 낙찰금액 {max(amounts) // 100_000_000:,}억 원.",
                               "inferred_from_awards", "회사 과거 실적(나라장터 낙찰정보)", type="수행실적"))
        qualifications["recent_awards"] = {"count": len(recent), "latest": latest.get("fnlSucsfDate"),
                                           "max_amount_krw": max(amounts)}
    return records, qualifications


def refresh_company_profile(session=None, today: date | None = None, *, use_network: bool = True) -> dict[str, Any]:
    """회사 정보를 다시 만든다. 실패해도 예외를 내지 않고 상태를 돌려준다(검토를 막지 않는다)."""
    today = today or date.today()
    settings = load_settings()
    bizno = str(settings.get("company_bizno") or "").replace("-", "")
    manual_path, out_path = manual_profile_path(), generated_profile_path()
    if not manual_path.is_file():
        return {"status": "skipped", "reason": f"기본 회사 자료가 없음: {manual_path}"}
    base = json.loads(manual_path.read_text(encoding="utf-8"))
    previous = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    status: dict[str, Any] = {"updated_at": datetime.now().isoformat(timespec="seconds"), "bizno": bizno, "errors": []}

    key = _service_key() if use_network else ""
    g2b = None
    if key and bizno:
        session = session or requests.Session()
        g2b = fetch_g2b_company(session, key, bizno)
        status["errors"] += g2b.pop("errors")
        status["g2b"] = "조회됨" if g2b.get("basic") or g2b.get("industries") else "결과 없음"
    else:
        status["g2b"] = "건너뜀(키 없음)" if use_network else "건너뜀(오프라인)"
    if g2b is None or status["g2b"] == "결과 없음":  # 이번에 못 받으면 이전 조회 결과를 유지
        g2b = (previous.get("auto_update") or {}).get("g2b_raw") or g2b

    awards = _stored_awards(bizno) if bizno else []
    if key and bizno:
        stored_dates = [d for d in map(_award_date, awards) if d]
        since = max(stored_dates) if stored_dates else today - timedelta(days=90)
        recent, errors = fetch_recent_awards(session, key, bizno, since, today, out_path.parent / "awards_recent")
        awards += recent
        status["errors"] += errors
    status["awards"] = len(awards)

    sw_registry = load_sw_registry(_path("company_sw_registry_file", "data/company/sw_business_registry.csv"))
    status["sw_registry"] = "없음(파일 미배치)" if sw_registry is None else ("등재 확인" if sw_registry.get("name") else "목록에 없음")
    records, qualifications = build_auto_records(g2b, awards, today, sw_registry)
    profile = dict(base)
    profile["records"] = [r for r in base.get("records", []) if not str(r.get("id", "")).startswith(AUTO_PREFIXES)] + records
    profile["qualifications"] = qualifications
    profile["auto_update"] = {**status, "g2b_raw": g2b}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "updated", "path": str(out_path), "records": len(records), **{k: v for k, v in status.items() if k != "updated_at"}}


REFRESH_ENV = "BID_REVIEW_COMPANY_REFRESH"  # "0"이면 자동 갱신을 끈다(테스트·오프라인 재현용)


def refresh_enabled() -> bool:
    return os.environ.get(REFRESH_ENV, "1") != "0"


def ensure_fresh(max_age_hours: float = 12, **kwargs) -> dict[str, Any]:
    """검토 시작 전: 생성 파일이 없거나 오래됐거나 기본 회사 자료가 더 새로우면 다시 만든다."""
    if not refresh_enabled():
        return {"status": "disabled"}
    out_path, manual_path = generated_profile_path(), manual_profile_path()
    if out_path.is_file():
        age = datetime.now().timestamp() - out_path.stat().st_mtime
        newer_manual = manual_path.is_file() and manual_path.stat().st_mtime > out_path.stat().st_mtime
        if age < max_age_hours * 3600 and not newer_manual:
            return {"status": "fresh", "path": str(out_path)}
    try:
        return refresh_company_profile(**kwargs)
    except Exception as exc:  # noqa: BLE001 — 회사 정보 갱신 실패가 검토를 막으면 안 된다
        return {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
