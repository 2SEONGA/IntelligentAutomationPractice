"""T3 결과 화면에 전달되는 검색 상태 회귀 방지 테스트."""
import unittest

from bid_review.rag.report_adapter import build_market_result


class MarketSearchStatusTests(unittest.TestCase):
    def test_threshold_miss_keeps_completed_search_status(self):
        market = build_market_result([], "none_above_threshold", checked_at="2026-12-01T00:00:00+00:00")

        self.assertEqual(market.similar_projects, [])
        self.assertEqual(market.similar_projects_search_status, "none_above_threshold")


    def test_missing_index_keeps_unavailable_status(self):
        status = "unavailable: 과거 사업 색인이 없습니다(scripts/build_past_projects.py 실행 필요)."
        market = build_market_result([], status, checked_at="2026-12-01T00:00:00+00:00")

        self.assertEqual(market.similar_projects, [])
        self.assertEqual(market.similar_projects_search_status, status)
