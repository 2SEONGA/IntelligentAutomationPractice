import { test } from "node:test";
import assert from "node:assert/strict";
import { summarizeCoreReview } from "./coreSummary.ts";

const claim = (field: string, status: string, extra: Record<string, unknown> = {}) => ({ field, status, checks: [], ...extra });

test("decisive items go first, others are reference, duplicates collapse", () => {
  const summary = summarizeCoreReview({
    categories: {
      amount: { claims: [
        claim("budget_krw", "confirmed"),
        claim("g2b_crosscheck_budget_krw", "human_review", { unresolved_questions: ["RFP 금액과 공고 금액의 VAT 포함/별도 기준을 원문에서 확인해 주세요."] }),
      ] },
      schedule: { claims: [
        claim("contract_period", "human_review", { unresolved_questions: ["수행기간 종류를 확인해 주세요."] }),
        claim("contract_period", "human_review", { unresolved_questions: ["수행기간 종류를 확인해 주세요."] }),
        claim("bid_deadline", "conflict", { checks: [{ status: "conflict", detail: "공고문과 RFP 마감일이 다릅니다." }],
          citations: [{ page: 3, document_type: "notice_pdf" }] }),
      ] },
    },
  });
  assert.equal(summary.total, 5);
  assert.equal(summary.confirmed, 1);
  assert.deepEqual(summary.mustCheck.map((i) => i.title), ["입찰 마감일", "사업금액 — 나라장터 공고와 대조"]);
  assert.equal(summary.mustCheck[0].conflict, true);
  assert.equal(summary.mustCheck[0].page, 3);
  assert.equal(summary.mustCheck[0].notice, true);
  assert.equal(summary.reference.length, 1, "같은 질문은 한 번만");
  assert.equal(summary.headline, "꼭 확인할 것 2가지 · 참고 1건");
});

test("change history becomes one must-check line; all confirmed reads plainly", () => {
  const changed = summarizeCoreReview({ categories: {}, g2b_change_history: { status: "changes_found", changes: [{}, {}] } });
  assert.equal(changed.mustCheck[0].title, "정정공고 2건");
  assert.equal(summarizeCoreReview({ categories: { amount: { claims: [claim("budget_krw", "confirmed")] } } }).headline,
    "모든 핵심정보가 확인됐어요");
});
