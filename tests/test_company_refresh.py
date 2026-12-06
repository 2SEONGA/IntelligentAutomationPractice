"""회사 정보 자동 갱신: 나라장터 업체정보 + 회사 과거 실적(낙찰) 추정 → 생성 파일."""
import json
from datetime import date

import pytest

from bid_review import company_refresh
from bid_review.models import CompanyProfile

BIZNO = "2028132975"


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def payload(items, code="00"):
    return {"response": {"header": {"resultCode": code}, "body": {"items": items, "totalCount": len(items)}}}


class FakeSession:
    def __init__(self, sanctions=None, ignore_filter=False):
        self.calls, self.sanctions, self.ignore_filter = [], sanctions or [], ignore_filter

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        expected = {"getPrcrmntCorpBasicInfo02": "3", "getPrcrmntCorpIndstrytyInfo02": "1", "getUnptRsttCorpInfo02": "1"}
        op = url.rsplit("/", 1)[-1]
        if op in expected and params.get("inqryDiv") != expected[op]:  # 명세상 사업자번호 조회 구분이 아니면 오류
            return FakeResponse(payload([], code="10"))
        if url.endswith("getPrcrmntCorpBasicInfo02"):
            return FakeResponse(payload([{"bizno": BIZNO, "corpNm": "주식회사 아이티센엔텍", "rgstDt": "2001-03-02"}]))
        if url.endswith("getPrcrmntCorpIndstrytyInfo02"):
            return FakeResponse(payload([
                {"bizno": BIZNO, "indstrytyNm": "소프트웨어사업자(컴퓨터관련서비스사업)", "indstrytyCd": "1468", "indstrytyStatsNm": "정상"},
                {"bizno": BIZNO, "indstrytyNm": "정보통신공사업", "indstrytyCd": "0036", "indstrytyStatsNm": "말소"},
            ]))
        if url.endswith("getUnptRsttCorpInfo02"):
            if self.ignore_filter:
                return FakeResponse(payload([{"bizno": "9999999999", "rsttEndDate": "2099-01-01"}]))
            return FakeResponse(payload(self.sanctions))
        return FakeResponse(payload([{"bidwinnrBizno": BIZNO, "bidNtceNo": "R26NEW", "bidNtceOrd": "000",
                                      "bidNtceNm": "신규 정보시스템 구축", "sucsfbidAmt": "5000000000", "fnlSucsfDate": "2026-12-01"}]))


@pytest.fixture
def paths(tmp_path, monkeypatch):
    manual = tmp_path / "company"
    manual.write_text(json.dumps({"company_name": "㈜아이티센엔텍", "records": [
        {"id": "CAP-1", "type": "법인기본정보", "title": "공개 자료", "document": "공시", "section": "s", "excerpt": "e",
         "verification_required": "원본 확인 필요"}]}, ensure_ascii=False), encoding="utf-8")
    awards = tmp_path / "awards.json"
    awards.write_text(json.dumps({"awards": [
        {"bidwinnrBizno": BIZNO, "bidNtceNo": "R26A", "bidNtceOrd": "000", "bidNtceNm": "국세청 운영", "sucsfbidAmt": "28000000000", "fnlSucsfDate": "2026-06-01"},
        {"bidwinnrBizno": "1111111111", "bidNtceNo": "R26B", "bidNtceOrd": "000", "bidNtceNm": "타사", "sucsfbidAmt": "1", "fnlSucsfDate": "2026-06-01"},
    ]}, ensure_ascii=False), encoding="utf-8")
    settings = {"company_profile_file": str(manual), "company_generated_file": str(tmp_path / "out/company_profile.json"),
                "company_awards_file": str(awards), "company_bizno": BIZNO}
    monkeypatch.setattr(company_refresh, "load_settings", lambda: settings)
    monkeypatch.setenv("G2B_SERVICE_KEY", "test-key")
    return tmp_path


def load(paths):
    return json.loads((paths / "out/company_profile.json").read_text(encoding="utf-8"))


def test_refresh_merges_g2b_and_award_inference(paths) -> None:
    result = company_refresh.refresh_company_profile(session=FakeSession(), today=date(2026, 12, 6))
    assert result["status"] == "updated" and result["g2b"] == "조회됨"
    data = load(paths)
    ids = {r["id"] for r in data["records"]}
    assert "CAP-1" in ids, "기본 회사 자료는 그대로 유지"
    assert {"AUTO-G2B-001", "AUTO-G2B-900", "AUTO-AWD-002", "AUTO-AWD-003"} <= ids
    industries = {i["name"]: i["valid"] for i in data["qualifications"]["industries"]}
    assert industries == {"소프트웨어사업자(컴퓨터관련서비스사업)": True, "정보통신공사업": False}
    assert data["qualifications"]["industries"][0]["code"] == "1468" and data["auto_update"]["errors"] == []
    assert data["qualifications"]["sanction"]["status"] == "없음"
    assert data["qualifications"]["g2b_registration"]["source"] == "g2b_api"
    assert data["qualifications"]["recent_awards"]["count"] == 2, "저장된 낙찰 + 이번 달 새 낙찰, 타사 제외"
    assert data["qualifications"]["sw_business"] == {"status": "확인", "source": "g2b_api",
                                                    "detail": "소프트웨어사업자(컴퓨터관련서비스사업)"}, "나라장터 업종으로 확인(CSV 불필요)"
    CompanyProfile.model_validate(data)  # 검토가 읽을 수 있는 형식


def test_active_sanction_and_ignored_filter(paths) -> None:
    company_refresh.refresh_company_profile(session=FakeSession(sanctions=[{"bizno": BIZNO, "rsttBgnDate": "2026-11-01", "rsttEndDate": "2027-05-01", "rsttProgrsNm": "제재중"}]),
                                            today=date(2026, 12, 6))
    sanction = next(r for r in load(paths)["records"] if r["id"] == "AUTO-G2B-900")
    assert sanction["explicitly_not_supported"] is True and load(paths)["qualifications"]["sanction"]["status"] == "제한 중"

    company_refresh.refresh_company_profile(session=FakeSession(ignore_filter=True), today=date(2026, 12, 6))
    assert "sanction" not in load(paths)["qualifications"], "다른 업체 목록을 '제재 없음'으로 읽지 않는다"


def test_offline_still_infers_from_awards(paths, monkeypatch) -> None:
    monkeypatch.delenv("G2B_SERVICE_KEY")
    monkeypatch.setattr(company_refresh, "_service_key", lambda: "")
    result = company_refresh.refresh_company_profile(today=date(2026, 12, 6))
    assert result["g2b"].startswith("건너뜀")
    q = load(paths)["qualifications"]
    assert q["g2b_registration"]["source"] == "inferred_from_awards" and q["sw_business"]["status"] == "추정"


def test_ensure_fresh_respects_switch(paths, monkeypatch) -> None:
    monkeypatch.setenv("BID_REVIEW_COMPANY_REFRESH", "0")
    assert company_refresh.ensure_fresh()["status"] == "disabled"
    monkeypatch.setenv("BID_REVIEW_COMPANY_REFRESH", "1")
    monkeypatch.setattr(company_refresh, "_service_key", lambda: "")
    assert company_refresh.ensure_fresh()["status"] == "updated"
    assert company_refresh.ensure_fresh()["status"] == "fresh"


def test_awards_fetch_stops_when_filter_ignored_and_refreshes_once_a_day(tmp_path) -> None:
    calls = []

    class Ignoring:
        def get(self, url, params=None, timeout=None):
            calls.append(params)
            assert params["bizno"] == BIZNO and params["inqryDiv"] == "2", "명세상 사업자번호 파라미터는 bizno, 개찰일 기준 2"
            other = [{"bidwinnrBizno": "1111111111", "bidNtceNo": f"X{i}"} for i in range(999)]
            return FakeResponse({"response": {"header": {"resultCode": "00"}, "body": {"items": other, "totalCount": 20000}}})

    awards, errors = company_refresh.fetch_recent_awards(Ignoring(), "k", BIZNO, date(2026, 12, 1), date(2026, 12, 6), tmp_path)
    assert len(calls) == 1 and awards == [] and "필터가 적용되지 않아" in errors[0], "한 페이지만 보고 중단(호출 한도 보호)"

    class Filtered:
        def get(self, url, params=None, timeout=None):
            calls.append(params)
            return FakeResponse(payload([{"bidwinnrBizno": BIZNO, "bidNtceNo": "R1", "bidNtceOrd": "000"}]))

    calls.clear()
    for _ in range(2):
        company_refresh.fetch_recent_awards(Filtered(), "k", BIZNO, date(2026, 12, 1), date.today(), tmp_path / "day")
    assert len(calls) == 1, "이번 달 낙찰도 하루에 한 번만 조회"
