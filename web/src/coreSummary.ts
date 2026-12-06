// T1.5 핵심정보 검증 결과를 담당자가 한눈에 볼 수 있게 요약한다.
// - "꼭 확인할 것": 판정에 직접 영향을 주는 항목(사업금액, 참가자격, 마감일)과 충돌 항목
// - "참고": 그 밖의 미확인 항목(접어서 보여줌)
// 내부 필드명·영어 상태값은 쓰지 않고, 같은 내용은 한 번만 보여준다.

export type CoreItem = {
  key: string;
  title: string;      // 무엇을 (예: "사업금액(배정예산)")
  question: string;   // 무엇을 확인하면 되는지 (한 문장)
  conflict: boolean;  // 문서끼리 값이 다름
  page?: number;      // 원문 쪽수
  notice?: boolean;   // 쪽수가 입찰공고문 기준인지
};

export type CoreSummary = {
  headline: string; mustCheck: CoreItem[]; reference: CoreItem[]; confirmed: number; total: number;
  conditions: string[];  // 조건부 Go 조건으로 넘긴 항목
};

const FIELD_TITLES: Record<string, string> = {
  budget_krw: "사업금액(배정예산)",
  estimated_price_krw: "추정가격",
  g2b_crosscheck_budget_krw: "사업금액 — 나라장터 공고와 대조",
  g2b_crosscheck_estimated_price_krw: "추정가격 — 나라장터 공고와 대조",
  bid_deadline: "입찰 마감일",
  proposal_deadline: "제안서 제출 마감일",
  g2b_bid_closing_time: "입찰 마감일 — 나라장터 공고와 대조",
  joint_venture_deadline: "공동수급 협정서 제출 마감일",
  contract_period: "사업(계약) 기간",
  g2b_joint_contract: "공동수급 허용 여부",
  g2b_license_limit: "업종(면허) 제한",
  eligibility_section_coverage: "참가자격 조항 전체",
};

// 판정(보류·No-Go)에 직접 영향을 주는 항목
const DECISIVE = new Set([
  "budget_krw", "g2b_crosscheck_budget_krw", "estimated_price_krw", "g2b_crosscheck_estimated_price_krw",
  "bid_deadline", "proposal_deadline", "g2b_bid_closing_time", "g2b_license_limit", "g2b_joint_contract",
]);

const NOTICE_FILES = ["notice.pdf", "notice.hwpx", "notice.hwp"];
/** 입찰공고문에서 나온 인용인지(아니면 제안요청서) */
export const isNoticeCitation = (citation: any): boolean =>
  NOTICE_FILES.includes(citation?.source_path) || citation?.document_type === "notice_pdf";

const CATEGORY_TITLES: Record<string, string> = { amount: "금액", eligibility: "참가자격", schedule: "기간·일정" };

export function titleOf(category: string, field: string, claim: any): string {
  if (FIELD_TITLES[field]) return FIELD_TITLES[field];
  if (field.startsWith("condition_")) {
    const text = typeof claim.claim === "string" ? claim.claim : "";
    return `참가자격 조건${text ? ` — ${text.length > 40 ? `${text.slice(0, 40)}…` : text}` : ""}`;
  }
  return CATEGORY_TITLES[category] ?? "기타 항목";
}

function questionOf(claim: any): string {
  const asked = (claim.unresolved_questions ?? []).find((q: unknown) => typeof q === "string" && q.trim());
  if (asked) return asked;
  const check = (claim.checks ?? []).find((c: any) => c.status !== "confirmed" && c.detail);
  return check?.detail ?? "원문에서 값을 확인해 주세요.";
}

export function summarizeCoreReview(verification: any): CoreSummary {
  const mustCheck: CoreItem[] = [];
  const reference: CoreItem[] = [];
  const seen = new Set<string>();
  let total = 0;
  let confirmed = 0;
  for (const [category, data] of Object.entries<any>(verification?.categories ?? {})) {
    for (const claim of data?.claims ?? []) {
      total += 1;
      if (claim.status === "confirmed") {
        confirmed += 1;
        continue;
      }
      const field = String(claim.field ?? "");
      const title = titleOf(category, field, claim);
      const question = questionOf(claim);
      const dedupe = `${title}|${question}`;
      if (seen.has(dedupe)) continue;
      seen.add(dedupe);
      const citation = (claim.citations ?? []).find((c: any) => c.page);
      const conflict = claim.status === "conflict";
      const item: CoreItem = {
        key: `${category}-${field}-${mustCheck.length + reference.length}`, title, question, conflict,
        page: citation?.page, notice: citation ? isNoticeCitation(citation) : undefined,
      };
      const decisive = conflict || DECISIVE.has(field) || field.startsWith("condition_");
      (decisive ? mustCheck : reference).push(item);
    }
  }
  mustCheck.sort((a, b) => Number(b.conflict) - Number(a.conflict));
  // 정정공고는 멈추지 않는다: 최신 차수로 바꿔 대조했다는 사실만 참고로 보여준다.
  const changes = verification?.g2b_change_history?.status === "changes_found" ? (verification.g2b_change_history.changes ?? []).length : 0;
  if (changes) {
    reference.unshift({
      key: "change-history", title: `정정공고 ${changes}건`, conflict: false,
      question: "최신 차수 공고 기준으로 금액·마감·자격을 대조했어요. 값이 다르면 위 '꼭 확인할 것'에 나와요.",
    });
  }
  // 멈추지 않지만 보고서에서 조건부 Go 조건으로 넘기는 항목 (예: 세금 포함 유무 확인 필요)
  const conditions: string[] = Array.isArray(verification?.conditions) ? verification.conditions : [];
  const headline = mustCheck.length
    ? `꼭 확인할 것 ${mustCheck.length}가지${reference.length ? ` · 참고 ${reference.length}건` : ""}`
    : reference.length ? `판정에 영향을 주는 미확인 항목은 없어요 · 참고 ${reference.length}건` : "모든 핵심정보가 확인됐어요";
  return { headline, mustCheck, reference, confirmed, total, conditions };
}
