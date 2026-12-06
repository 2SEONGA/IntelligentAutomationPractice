import assert from "node:assert/strict";
import test from "node:test";
import { splitChecks, splitRationale } from "./plainText.ts";

test("판정 근거 줄을 태그와 내용으로 나눈다", () => {
  assert.deepEqual(splitRationale("[결정적 이유] 기업 규모 제한 미충족"), { tag: "결정적 이유", text: "기업 규모 제한 미충족" });
  assert.deepEqual(splitRationale("태그 없음"), { tag: "", text: "태그 없음" });
});

test("반복된 확인 문구는 한 번만", () => {
  assert.deepEqual(splitChecks("원본 증빙 필요; 인증서 확인; 원본 증빙 필요"), ["원본 증빙 필요", "인증서 확인"]);
  assert.deepEqual(splitChecks(""), []);
});
