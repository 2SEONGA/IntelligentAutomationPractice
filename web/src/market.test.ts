import { test } from "node:test";
import assert from "node:assert/strict";
import { similarProjectTitle } from "./market.ts";

test("T3 제목은 검색 완료 후 기준 이상 후보가 없음을 표시한다", () => {
  assert.equal(similarProjectTitle(0, "none_above_threshold"), "기준 이상 후보 0건");
});

test("T3 제목은 과거 사업 색인이 없어 검색하지 못한 상태를 표시한다", () => {
  assert.equal(
    similarProjectTitle(0, "unavailable: 과거 사업 색인이 없습니다(scripts/build_past_projects.py 실행 필요)."),
    "검색 불가 · 과거 사업 색인 없음",
  );
});

test("T3 후보가 있으면 기존 결과 제목을 유지한다", () => {
  assert.equal(similarProjectTitle(5, "found 5"), "유사 과거 사업 5건");
});
