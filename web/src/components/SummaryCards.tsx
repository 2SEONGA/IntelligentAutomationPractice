import { SectionMessage, Typography } from "@montage-ui/core";
import type { Participation, ParticipationCondition, RunDetail } from "../types";
import { amountRatio, eok, recommendationsDiffer, scoreLabel, toneOf } from "../summary";
import StatusBadge from "./StatusBadge";

const TONE_COLOR = {
  Go: "semantic.foreground.positive.primary",
  "No-Go": "semantic.foreground.negative.primary",
  보류: "semantic.foreground.cautionary.primary",
} as const;

function Card({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="panel stack" style={{ gap: 6 }}>
      <Typography display="block" variant="label2" weight="bold" color="semantic.foreground.neutral.secondary">{label}</Typography>
      {children}
    </div>
  );
}

export default function SummaryCards({ run }: { run: RunDetail }) {
  const report = run.report;
  const summary = run.checklist.summary;
  const amount = report.project_scale?.amount_krw ?? null;
  const humanEnteredAmount = run.core_review?.human_budget_override?.value === amount;
  const ratio = amountRatio(amount);
  const tone = toneOf(report.decision_status);
  return (
    <>
      <div className="kpis">
        <Card label={report.preliminary ? "AI 권고 (사전 판정)" : "AI 권고"}>
          <Typography display="block" variant="title2" weight="bold" color={TONE_COLOR[tone]}>
            {report.decision_label || report.decision_status}
          </Typography>
          <div className="row" style={{ gap: 6 }}>
            <Typography variant="caption1" color="semantic.foreground.neutral.secondary">체크리스트 권고</Typography>
            <StatusBadge label={summary.recommendation} tone={toneOf(summary.recommendation)} />
          </div>
        </Card>
        <Card label="사업금액">
          <Typography display="block" variant="title2" weight="bold">{amount == null ? "원문 확인 필요" : eok(amount)}</Typography>
          {humanEnteredAmount && <Typography variant="caption1" color="semantic.foreground.neutral.secondary">담당자 직접 입력</Typography>}
          {ratio != null && (
            <>
              <div className="bar"><i style={{ width: `${ratio}%` }} /></div>
              <Typography variant="caption1" color="semantic.foreground.neutral.secondary">과거 낙찰 하한 40억의 {ratio}%</Typography>
            </>
          )}
        </Card>
        <Card label="체크리스트 1단계 · 참가 가능">
          <Typography display="block" variant="title2" weight="bold">{summary.knockout_passed} / 4</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {summary.knockout_result === "통과" ? "모두 충족" : summary.knockout_result === "No-Go" ? "미충족 항목 있음" : "담당자 확인 필요 항목 있음"}
          </Typography>
        </Card>
        <Card label="체크리스트 2단계 · 점수">
          <Typography display="block" variant="title2" weight="bold">{scoreLabel(summary.score, summary.score_max)}<Typography variant="body2" color="semantic.foreground.neutral.secondary"> / 10점</Typography></Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {summary.undetermined > 0 ? `${summary.undetermined}개 항목 미정 · 확인하면 점수가 정해져요 · ` : ""}6점 이상 Go · 4~5점 검토
          </Typography>
        </Card>
      </div>
      <FinalReviewNote review={run.core_review as Record<string, any> | null} />
      <RagUsagePanel rows={((run.core_review as Record<string, any> | null)?.report_details?.rag_usage ?? []) as RagRow[]} />
      {report.participation && <ParticipationPanel participation={report.participation} />}
      {recommendationsDiffer(report.decision_status, summary.recommendation) && (
        <SectionMessage variant="cautionary" description={`보고서는 '${report.decision_status}', 체크리스트는 '${summary.recommendation}'입니다.`}>
          보고서 권고와 체크리스트 권고가 다릅니다. 근거를 확인하세요
        </SectionMessage>
      )}
    </>
  );
}

type RagRow = { stage: string; query: string; found: string; used_for: string; effect: string };

/** RAG 검색 근거 → 판단 반영: 어떤 질의로 무엇을 찾았고 어느 항목의 판단에 어떻게 쓰였는지(T1.5·T2·T3). */
function RagUsagePanel({ rows }: { rows: RagRow[] }) {
  if (!rows.length) return null;
  const changed = rows.filter((r) => r.effect.includes("→")).length;
  return (
    <div className="panel stack" style={{ gap: 8 }}>
      <Typography display="block" variant="headline2" weight="bold">RAG 검색 근거 → 판단 반영</Typography>
      <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">
        검색 {rows.length}건 중 {changed}건이 항목의 상태를 바꿨어요. 기술·역량은 '부분 충족'까지만 올리고, 참가자격·인력 판정은 검색으로 바꾸지 않아요.
      </Typography>
      <div className="table-scroll"><table className="data-table">
        <thead><tr><th style={{ width: 130 }}>단계</th><th>검색 질의</th><th>찾은 문서·청크</th><th style={{ width: 150 }}>쓰인 항목</th><th>판단에 준 영향</th></tr></thead>
        <tbody>
          {rows.slice(0, 60).map((r, i) => (
            <tr key={i}>
              <td><Typography variant="label2" weight="bold">{r.stage}</Typography></td>
              <td><Typography variant="caption1">{r.query}</Typography></td>
              <td><Typography variant="caption1">{r.found}</Typography></td>
              <td><Typography variant="caption1">{r.used_for}</Typography></td>
              <td><Typography variant="caption1" color={r.effect.includes("→") ? "semantic.foreground.positive.primary" : undefined}>{r.effect}</Typography></td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </div>
  );
}

/** LangGraph t4_route → final_review 상태. 결재(본부장 결정)가 이 중단 지점을 재개한다. */
function FinalReviewNote({ review }: { review: Record<string, any> | null }) {
  if (!review) return null;
  const reason = review.routing_plan_after_report?.reason as string | undefined;
  if (review.decision === "final_review_required") {
    return (
      <SectionMessage variant="cautionary" description={`${reason ?? "보고서 검증에서 사람 확인이 필요해요."} 결재를 올리면 본부장 결정으로 검토 흐름이 끝나요.`}>
        최종 검토가 필요해요
      </SectionMessage>
    );
  }
  if (review.decision === "final_review_complete" || review.decision === "final_review_rejected") {
    const last = (review.final_review_history ?? []).at(-1) ?? {};
    return (
      <SectionMessage variant="info" description={`${last.reviewer ?? ""} · ${last.note ?? ""}`}>
        {review.decision === "final_review_complete" ? `최종 검토 완료: ${review.final_decision}` : "최종 검토에서 반려됨"}
      </SectionMessage>
    );
  }
  const advisories: any[] = [...(review.report_validation?.advisories ?? []), ...(review.agent23_evaluation?.advisories ?? [])];
  if (review.routing_plan_after_report?.action === "end") {
    return (
      <div className="stack" style={{ gap: 4 }}>
        <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">
          차단성 검증 항목이 없고 판정이 정해져 자동 검토 흐름은 끝났어요({reason}).
        </Typography>
        {advisories.length > 0 && (
          <details>
            <summary style={{ cursor: "pointer" }}><Typography variant="caption1">참고 항목 {advisories.length}건(결재 때 함께 보세요)</Typography></summary>
            <ul className="aligned-list">
              {advisories.slice(0, 40).map((a, i) => <li key={i}><Typography variant="caption1">{a.check_id}: {a.detail}</Typography></li>)}
            </ul>
          </details>
        )}
      </div>
    );
  }
  return null;
}

const STATUS_TONE: Record<string, string> = { "충족": "Go", "미충족": "No-Go", "정보 없음": "보류", "확보 필요": "조건부 Go", "제출 준비": "none", "참고": "none" };

/** 공고별 참가 조건: 법적 필수 / 기간 안에 확보 가능을 표로, 참고는 접어서 보여준다. */
function ParticipationPanel({ participation }: { participation: Participation }) {
  const main = participation.conditions.filter((c) => c.category !== "참고");
  const reference = participation.conditions.filter((c) => c.category === "참고");
  const row = (c: ParticipationCondition) => (
    <tr key={c.id}>
      <td>{c.category}</td>
      <td><b>{c.label}</b></td>
      <td><StatusBadge label={c.status} tone={STATUS_TONE[c.status] ?? "none"} /></td>
      <td>{c.basis}{c.source ? <Typography variant="caption1" color="semantic.foreground.neutral.secondary"> ({c.source})</Typography> : null}</td>
      <td>
        {c.pages.length ? `${c.documents.includes("notice_pdf") ? "공고문" : "제안요청서"} ${c.pages.join(", ")}쪽` : ""}
        {c.texts[0] && <details><summary style={{ cursor: "pointer" }}>원문</summary>{c.texts.map((t) => <div key={t}>· {t}</div>)}</details>}
      </td>
    </tr>
  );
  return (
    <div className="panel stack" style={{ gap: 8 }}>
      <Typography variant="headline2" weight="bold">참가 조건 판정</Typography>
      <Typography variant="body2">{participation.summary}</Typography>
      {main.length > 0 && (
        <table className="data-table">
          <thead><tr><th>구분</th><th>조건</th><th>판정</th><th>근거</th><th>공고문</th></tr></thead>
          <tbody>{main.map(row)}</tbody>
        </table>
      )}
      {(participation.search_log ?? []).length > 0 && (
        <details>
          <summary style={{ cursor: "pointer" }}>
            확인 필요 조건 자동 검색 기록 {participation.search_log!.length}건
            {participation.search_cost_usd ? ` · 웹 검색 비용 $${participation.search_cost_usd.toFixed(4)}` : ""}
          </summary>
          {participation.search_log!.map((log, i) => (
            <Typography key={i} display="block" variant="caption1">
              · {log.step === "rag" ? "회사 정보 RAG" : log.step === "web" ? "웹 검색" : "저장된 확인 결과"}
              {log.condition ? ` — ${log.condition}` : ""}
              {log.status ? `: ${log.status}` : ""}{log.answer ? `: ${log.answer}` : ""}
              {log.urls?.length ? ` (${log.urls.join(", ")})` : ""}{log.hits?.length ? ` (후보 ${log.hits.join(", ")})` : ""}
              {log.cost_usd !== undefined ? ` · 검색 ${log.web_search_calls ?? 0}회, $${log.cost_usd.toFixed(4)}` : ""}
            </Typography>
          ))}
        </details>
      )}
      {(reference.length > 0 || participation.dropped_sentences > 0) && (
        <details>
          <summary style={{ cursor: "pointer" }}>
            참고 조건 {reference.length}건 · 참가자격 절 밖이라 조건으로 보지 않은 문장 {participation.dropped_sentences}건
          </summary>
          <table className="data-table"><tbody>{reference.map(row)}</tbody></table>
        </details>
      )}
    </div>
  );
}
