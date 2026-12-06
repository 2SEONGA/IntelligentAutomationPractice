import { Typography } from "@montage-ui/core";
import StatusBadge from "../StatusBadge";
import { splitChecks } from "../../plainText";

// 회사 역량 매칭: 제안요청서 요구사항마다 우리 회사 자료로 뒷받침되는지 본 결과.
// 처음 보는 사람이 읽을 수 있게 요구사항 ID 대신 요구사항 내용을 보여주고, 같은 문구가 반복되는 확인 사항은 한 번만 보여준다.

const TONE: Record<string, string> = { 충족: "Go", "부분 충족": "보류", 미충족: "No-Go", "확인 필요": "none" };
const STATUS_HELP: Record<string, string> = {
  충족: "회사 자료에 분명한 근거가 있어요",
  "부분 충족": "관련 경험은 있지만 입찰 제출용 증빙(실적증명서·인증서 원본 등)은 따로 확인해야 해요",
  "확인 필요": "회사 자료에서 근거를 찾지 못했어요(없다는 뜻은 아니에요)",
  미충족: "회사 자료로 보면 수행하기 어려워요",
};
const GROUPS: { key: string; title: string; note: string }[] = [
  { key: "TECH", title: "기술 요구사항", note: "제안요청서가 요구하는 기능·기술을 회사가 해 본 적이 있는지" },
  { key: "STAFF", title: "투입 인력", note: "요구하는 자격·경력의 인력을 낼 수 있는지" },
  { key: "ELIG", title: "참가자격 문장", note: "참가자격 충족 여부는 요약 탭 '참가 조건 판정'에서 나라장터 업체정보와 대조해 정해요. 여기는 문서 근거 대조 기록이에요." },
];

function groupOf(id: string): string {
  if (id.startsWith("ELIG")) return "ELIG";
  if (id.startsWith("STAFF")) return "STAFF";
  return "TECH";
}


function requirementText(id: string, rfp: Record<string, any> | null | undefined): string {
  if (!rfp) return "";
  if (id.startsWith("ELIG-")) {
    const item = (rfp.eligibility_requirements ?? [])[Number(id.slice(5)) - 1];
    return item ? `${item.name}${item.details && item.details !== item.name ? ` — ${item.details}` : ""}` : "";
  }
  const all = [...(rfp.requirements ?? []), ...(rfp.staffing_requirements ?? [])];
  const item = all.find((r: any) => r.id === id);
  return item ? String(item.name ?? item.details ?? "") : "";
}

function MatchRow({ match, rfp }: { match: any; rfp?: Record<string, any> | null }) {
  const text = requirementText(match.requirement_id, rfp);
  const checks = splitChecks(match.gap_or_check_item || match.score_rationale || "");
  const evidence: any[] = match.company_evidence ?? [];
  return (
    <tr>
      <td style={{ verticalAlign: "top" }}>
        <Typography display="block" variant="body2">{text || match.requirement_id}</Typography>
        {text && <Typography variant="caption1" color="semantic.foreground.neutral.tertiary">{match.requirement_id}</Typography>}
      </td>
      <td style={{ verticalAlign: "top" }}><StatusBadge label={match.status} tone={TONE[match.status] ?? "none"} /></td>
      <td style={{ verticalAlign: "top" }}>
        {match.rag_effect?.startsWith("확인 필요 →") && (
          <Typography display="block" variant="caption1" color="semantic.foreground.positive.primary">RAG 반영: {match.rag_effect}</Typography>
        )}
        {evidence.length > 0 && (
          <Typography display="block" variant="body2">
            회사 근거: {evidence.map((e) => e.title || e.section || e.document).filter(Boolean).slice(0, 3).join(", ")}
          </Typography>
        )}
        <Typography display="block" variant="body2" color="semantic.foreground.neutral.secondary">{checks[0] ?? STATUS_HELP[match.status]}</Typography>
        {checks.length > 1 && (
          <details>
            <summary style={{ cursor: "pointer" }}><Typography variant="caption1">확인할 것 {checks.length - 1}개 더</Typography></summary>
            <ul className="aligned-list">{checks.slice(1).map((c, i) => <li key={i}><Typography variant="caption1">{c}</Typography></li>)}</ul>
          </details>
        )}
        {(match.retrieved_candidates ?? []).length > 0 && (
          <details>
            <summary style={{ cursor: "pointer" }}><Typography variant="caption1">회사 자료 검색 후보 {match.retrieved_candidates.length}건(판정에는 쓰지 않음)</Typography></summary>
            {(match.retrieved_candidates as any[]).map((candidate, j) => (
              <div key={`${candidate.record_id}-${j}`} className="stack" style={{ gap: 2, marginTop: 6 }}>
                <Typography variant="label2" weight="bold">{candidate.title}</Typography>
                <Typography variant="caption1">{candidate.excerpt}</Typography>
                {typeof candidate.source_url === "string" && candidate.source_url.startsWith("https://") ? (
                  <a href={candidate.source_url} target="_blank" rel="noopener noreferrer">출처 원문 열기</a>
                ) : null}
              </div>
            ))}
          </details>
        )}
      </td>
    </tr>
  );
}

export default function CapabilityTab({ capability, rfp }: { capability: Record<string, any>; rfp?: Record<string, any> | null }) {
  const matches: any[] = [...(capability.requirement_matches ?? []), ...(capability.staffing_matches ?? []), ...(capability.eligibility_matches ?? [])];
  const fit = capability.fit_score ?? {};
  const review: string[] = [...new Set<string>(capability.human_review_items ?? [])];
  const counts = matches.reduce<Record<string, number>>((acc, m) => ({ ...acc, [m.status]: (acc[m.status] ?? 0) + 1 }), {});
  return (
    <div className="stack">
      <div className="panel stack" style={{ gap: 8 }}>
        <Typography display="block" variant="headline2" weight="bold">회사 역량 매칭</Typography>
        <Typography display="block" variant="body2">
          제안요청서의 요구사항마다 우리 회사 자료(공시·홈페이지·나라장터 실적)에 근거가 있는지 맞춰 본 결과예요.
          참가 가능 여부(법적 자격)가 아니라 <b>수행 능력</b>을 보는 곳이에요.
        </Typography>
        <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
          {["충족", "부분 충족", "확인 필요", "미충족"].map((s) => (
            <span key={s} className="row" style={{ gap: 4 }}>
              <StatusBadge label={s} tone={TONE[s]} /><Typography variant="label2">{counts[s] ?? 0}건</Typography>
            </span>
          ))}
        </div>
        <ul className="aligned-list">
          {Object.entries(STATUS_HELP).map(([s, help]) => <li key={s}><Typography variant="caption1"><b>{s}</b>: {help}</Typography></li>)}
        </ul>
        {fit.value != null && (
          <Typography display="block" variant="body2">
            요구사항 적합도 <b>{fit.value}%</b> — 중요도를 반영해 요구사항 중 회사 자료로 뒷받침되는 비율이에요(충족 1, 부분 충족 0.5로 계산).
          </Typography>
        )}
        {capability.company_evidence_notice ? (
          <details>
            <summary style={{ cursor: "pointer" }}><Typography variant="caption1">회사 자료를 쓰는 원칙 보기</Typography></summary>
            <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">{capability.company_evidence_notice}</Typography>
          </details>
        ) : null}
      </div>
      {GROUPS.map((group) => {
        const rows = matches.filter((m) => groupOf(String(m.requirement_id)) === group.key);
        if (!rows.length) return null;
        const body = (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th>요구사항</th><th style={{ width: 100 }}>판단</th><th style={{ width: "45%" }}>근거와 확인할 것</th></tr></thead>
            <tbody>{rows.map((m, i) => <MatchRow key={`${i}-${m.requirement_id}`} match={m} rfp={rfp} />)}</tbody>
          </table></div>
        );
        return (
          <div className="panel stack" style={{ gap: 8 }} key={group.key}>
            {group.key === "ELIG" ? (
              <details>
                <summary style={{ cursor: "pointer" }}><b>{group.title} {rows.length}건</b> · {group.note}</summary>
                {body}
              </details>
            ) : (
              <>
                <Typography display="block" variant="headline2" weight="bold">{group.title} {rows.length}건</Typography>
                <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">{group.note}</Typography>
                {body}
              </>
            )}
          </div>
        );
      })}
      {review.length > 0 ? (
        <details className="panel">
          <summary style={{ cursor: "pointer" }}><b>담당자가 원본 증빙으로 확인할 것 {review.length}건</b></summary>
          <ul className="aligned-list">
            {review.map((item, i) => <li key={i}><Typography variant="body2">{item}</Typography></li>)}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
