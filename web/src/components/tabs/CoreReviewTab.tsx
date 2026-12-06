import { useState } from "react";
import { Button, SectionMessage, TextArea, Typography } from "@montage-ui/core";
import { updateCoreReview } from "../../api";
import type { Role } from "../../role";
import type { RunDetail } from "../../types";
import PageLink from "../PageLink";
import CapabilityTab from "./CapabilityTab";
import { similarProjectTitle } from "../../market";
import StatusBadge from "../StatusBadge";
import StateHistory from "../StateHistory";
import ReviewMemoryPanel from "../ReviewMemoryPanel";
import { isNoticeCitation, summarizeCoreReview, titleOf, type CoreItem } from "../../coreSummary";

type Props = { run: RunDetail; role: Role; onChanged: () => void; onOpenRun?: (runId: string) => void };
const LABELS: Record<string, string> = { amount: "금액", eligibility: "참가자격", schedule: "기간·일정" };
const STATUS: Record<string, string> = {
  confirmed: "확인 완료", retrieve_more: "문서에서 다 찾지 못함", conflict: "문서끼리 값이 다름", human_review: "담당자 확인 필요",
};
// 시스템 조회 상태 코드 → 쉬운 말
const LOOKUP: Record<string, string> = {
  found: "조회됨", not_found: "해당 공고를 찾지 못함", not_requested: "공고번호가 없어 조회하지 않음",
  not_attempted: "공고번호가 없어 조회하지 않음", failed: "조회 실패", error: "조회 실패", skipped: "조회하지 않음",
};
const lookup = (code?: string) => (code ? LOOKUP[code] ?? code : "조회하지 않음");

// 공고문 인용: 실행 폴더 공고문(notice.pdf/.hwpx/.hwp)에서 추출했거나 RAG 색인의 공고문 chunk(document_type은 형식과 상관없이 notice_pdf)
const isNotice = isNoticeCitation;

export default function CoreReviewTab({ run, role, onChanged, onOpenRun }: Props) {
  const [reason, setReason] = useState("");
  const [confirmedBudget, setConfirmedBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const review = run.core_review as Record<string, any> | null;
  const audit = run.core_review_audit as Record<string, any> | null;
  const verification = review?.verification as Record<string, any> | undefined;
  const awaitingReview = review?.decision === "human_review_required";
  const budgetConfirmationRequired = (verification?.categories?.amount?.claims ?? []).some((claim: any) =>
    ["budget_krw", "g2b_crosscheck_budget_krw"].includes(claim.field) && claim.status !== "confirmed",
  );
  const confirmedBudgetKrw = /^[1-9]\d*$/.test(confirmedBudget) ? Number(confirmedBudget) : null;
  const hasValidConfirmedBudget = confirmedBudgetKrw != null && Number.isSafeInteger(confirmedBudgetKrw);
  const noticeFile = run.files.notice ?? run.files.notice_pdf ?? null;  // 실제 저장된 공고문(PDF가 아니면 HWPX·HWP)
  const canEdit = role === "staff" && run.is_current && ["검토 완료", "보완 요청"].includes(run.workflow.status);
  const summary = verification ? summarizeCoreReview(verification) : null;
  const itemLine = (item: CoreItem) => (
    <span>
      <b>{item.title}</b>{item.conflict ? " · 문서끼리 값이 달라요" : ""} — {item.question}
      {item.page ? <> {" "}<PageLink runId={run.id} page={item.page}
        pdfAvailable={item.notice ? !!noticeFile : !!run.files.pdf}
        fileName={item.notice ? noticeFile ?? "notice.pdf" : "rfp.pdf"} />
        <Typography variant="caption1" color="semantic.foreground.neutral.secondary"> ({item.notice ? "입찰공고문" : "제안요청서"} {item.page}쪽)</Typography></> : null}
    </span>
  );

  const act = async (action: "analyze" | "approve_and_run_t2" | "reject") => {
    setBusy(true);
    setError("");
    try {
      const saved = await updateCoreReview(run.id, action, reason, action === "approve_and_run_t2" ? confirmedBudgetKrw ?? undefined : undefined);
      setReason("");
      setConfirmedBudget("");
      // 검증·승인은 새 보고서를 만든다(승인 → T4 보고서). 그 보고서로 이동한다.
      if (saved.run_id && saved.run_id !== run.id && onOpenRun) onOpenRun(saved.run_id);
      else onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const reviewPanel = (
    <div className="panel stack" style={{ gap: 12 }}>
      <Typography variant="headline2" weight="bold">담당자 검토</Typography>
      <Typography variant="body2">위 항목을 원문에서 확인했으면 확인한 내용을 적고 승인하세요. 회사 역량·유사 사업 분석과 종합 보고서를 이어서 만들어요(자동 검증 기록은 그대로 남아요).</Typography>
      {budgetConfirmationRequired && (
        <label className="stack" style={{ gap: 6 }}>
          <Typography variant="label2" weight="bold">확인한 사업금액(원) · 직접 입력</Typography>
          <input type="text" inputMode="numeric" pattern="[0-9]*" value={confirmedBudget}
            placeholder="예: 1200000000" aria-label="확인한 사업금액(원) 직접 입력"
            onChange={(e) => setConfirmedBudget(e.target.value.replace(/\s/g, ""))} />
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">VAT 포함 사업금액을 원 단위로 입력하세요. 쉼표 없이 숫자만 입력할 수 있습니다.</Typography>
        </label>
      )}
      <TextArea minRows={3} maxLength={1000} value={reason} placeholder="미확인 항목을 확인했거나 수용한 근거를 입력하세요 (필수)"
        onChange={(e) => setReason(e.target.value)} />
      <div className="row">
        <Button color="negative" variant="outlined" disabled={!reason.trim() || busy} loading={busy} onClick={() => act("reject")}>진행하지 않음(반려)</Button>
        <span className="grow" />
        <Button color="primary" disabled={!reason.trim() || busy || (budgetConfirmationRequired && !hasValidConfirmedBudget)} loading={busy} onClick={() => act("approve_and_run_t2")}>승인하고 분석 이어서 하기</Button>
      </div>
    </div>
  );

  return (
    <div className="stack">
      <div className="panel stack" style={{ gap: 12 }}>
        <div className="row">
          <Typography className="grow" variant="headline2" weight="bold">핵심정보 검증</Typography>
          {verification && <StatusBadge label={STATUS[verification.status] ?? verification.status} tone={verification.status === "confirmed" ? "Go" : "보류"} />}
          {canEdit && (!review || review.decision === "human_rejected") && <Button size="small" loading={busy} onClick={() => act("analyze")}>{review ? "다시 검증" : "검증 실행"}</Button>}
        </div>
        <Typography variant="body2" color="semantic.foreground.neutral.secondary">
          판정에 꼭 필요한 사업금액·참가자격·마감일을 문서(제안요청서·입찰공고문)와 나라장터 공고에서 서로 맞춰 봐요.
          값을 못 찾았거나 문서끼리 다르면 여기서 멈추고 담당자 확인을 기다려요. 확인 후 승인하면 회사 역량·유사 사업 분석과 종합 보고서까지 이어서 만들어요.
        </Typography>
        {error && <SectionMessage variant="negative">{error}</SectionMessage>}
        {!review && <SectionMessage variant="info">아직 T1.5 검증 결과가 없습니다. 검토 실행을 눌러 분석을 시작하세요.</SectionMessage>}
        {review?.decision === "human_approved_company_matching_complete" && (
          <SectionMessage variant="cautionary">
            담당자가 미확인 항목을 확인하고 T2 진행을 승인했습니다. T1.5 상태는 원래 판정대로 보존됩니다.
            {review.human_override?.note ? ` 승인 사유: ${review.human_override.note}` : ""}
          </SectionMessage>
        )}
        {review?.decision === "human_rejected" && (
          <SectionMessage variant="negative">담당자가 T2 진행을 반려했습니다. 사유: {review.review_note}</SectionMessage>
        )}
        {summary && (
          <div className="stack" style={{ gap: 8 }}>
            <Typography variant="headline2" weight="bold">{summary.headline}</Typography>
            <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
              핵심정보 {summary.total}개 중 {summary.confirmed}개는 자동으로 확인됐어요. 아래만 원문과 비교해 보면 됩니다.
            </Typography>
            {summary.mustCheck.length > 0 && (
              <ol className="stack" style={{ gap: 6, margin: 0, paddingLeft: 20 }}>
                {summary.mustCheck.map((item) => <li key={item.key}>{itemLine(item)}</li>)}
              </ol>
            )}
            {summary.conditions.length > 0 && (
              <SectionMessage variant="info">조건부 Go 조건으로 보고서에 넘겨요: {summary.conditions.join(", ")}</SectionMessage>
            )}
            {summary.reference.length > 0 && (
              <details>
                <summary style={{ cursor: "pointer" }}>참고 항목 {summary.reference.length}건 (판정에 직접 영향 없음)</summary>
                <ul className="stack" style={{ gap: 6, marginTop: 8, paddingLeft: 20 }}>
                  {summary.reference.map((item) => <li key={item.key}>{itemLine(item)}</li>)}
                </ul>
              </details>
            )}
          </div>
        )}
        {verification && (
        <details>
          <summary style={{ cursor: "pointer" }}>시스템 조회 상태 (나라장터 공고·첨부파일·정정 이력, 공고문 읽기)</summary>
          <div className="stack" style={{ gap: 8, marginTop: 8 }}>
        {verification ? (
          <SectionMessage variant={verification.g2b_lookup_status === "found" ? "info" : "cautionary"}>
            나라장터 공고 조회: {lookup(verification.g2b_lookup_status)}
            {verification.g2b_lookup_error ? ` · ${verification.g2b_lookup_error}` : ""}
          </SectionMessage>
        ) : null}
        {verification ? (
          <SectionMessage variant={verification.notice_pdf_status === "analyzed" ? "info" : "cautionary"}>
            공고문{noticeFile && !noticeFile.endsWith(".pdf") ? `(${noticeFile.split(".").pop()?.toUpperCase()})` : " PDF"} 읽기: {verification.notice_pdf_status === "analyzed" ? "글자를 읽었어요" : verification.notice_pdf_status === "unavailable" ? "파일을 찾지 못해 읽지 못했어요" : "입찰공고문을 올리지 않았어요(제안요청서만으로 검토)"}
          </SectionMessage>
        ) : null}
        {verification ? (
          <SectionMessage variant={verification.g2b_attachment_lookup_status === "found" ? "info" : "cautionary"}>
            나라장터 첨부파일 목록 조회: {lookup(verification.g2b_attachment_lookup_status)}
            {verification.g2b_attachment_lookup_error ? ` · ${verification.g2b_attachment_lookup_error}` : ""}
          </SectionMessage>
        ) : null}
        {verification?.g2b_attachment_comparison ? (
          <SectionMessage variant={verification.g2b_attachment_comparison.status === "byte_match" ? "info" : "cautionary"}>
            올린 공고문과 나라장터 첨부 비교: {verification.g2b_attachment_comparison.status === "byte_match" ? "같은 파일이에요." : verification.g2b_attachment_comparison.status === "byte_mismatch" ? "다른 파일이에요(정정 전 판본일 수 있어요). 정정 이력과 내용을 대조하세요." : "비교하지 못했어요(공고번호가 없거나 첨부를 받지 못함)."}
            {verification.g2b_attachment_comparison.local_sha256 ? ` · 로컬 SHA-256 ${verification.g2b_attachment_comparison.local_sha256}` : ""}
            {verification.g2b_attachment_comparison.g2b_sha256 ? ` · API 첨부 SHA-256 ${verification.g2b_attachment_comparison.g2b_sha256}` : ""}
          </SectionMessage>
        ) : null}
        {verification?.g2b_change_history?.status ? (
          <SectionMessage variant={verification.g2b_change_history.status === "no_changes" ? "info" : "cautionary"}>
            나라장터 변경이력: {verification.g2b_change_history.status === "no_changes" ? "변경(정정) 이력 없음" : verification.g2b_change_history.status === "changes_found" ? `${verification.g2b_change_history.changes.length}건 — 정정 후 값과 인용 판본을 대조하세요` : `조회 실패${verification.g2b_change_history.error ? ` · ${verification.g2b_change_history.error}` : ""}`}
            {((verification.g2b_change_history.changes ?? []) as any[]).map((row, index) => (
              <div key={index}>· {row.chgDt} 차수 {row.bidNtceOrd} {row.chgItemNm}: {row.bfchgVal ?? "-"} → {row.afchgVal ?? "-"}</div>
            ))}
          </SectionMessage>
        ) : null}
          </div>
        </details>
        )}
      </div>
      {canEdit && awaitingReview && reviewPanel}

      {(verification?.linked_attachments ?? []).length > 0 ? (
        <div className="panel stack" style={{ gap: 8 }}>
          <Typography variant="headline2" weight="bold">나라장터 공고 첨부</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {verification?.g2b_attachment_lookup_status === "found" ? "공고번호·차수 기준 첨부파일정보 오퍼레이션의 URL입니다." : "목록 응답 fallback 첨부 URL입니다. 별도 첨부정보 조회는 완료되지 않았습니다."} 파일 본문을 확인하기 전까지 판본 확인 완료로 보지 않습니다.
          </Typography>
          {((verification?.linked_attachments ?? []) as any[]).map((attachment, index) => (
            <div key={`${attachment.name}-${index}`}>
              <Typography variant="body2">{attachment.name} · {attachment.document_kind ?? attachment.kind} · {attachment.metadata_source ?? "목록 응답"}</Typography>
              {typeof attachment.url === "string" && attachment.url.startsWith("https://") ? (
                <a className="page-link" href={attachment.url} target="_blank" rel="noopener noreferrer">첨부 원문 열기</a>
              ) : <Typography variant="caption1">유효한 HTTPS 링크가 없습니다.</Typography>}
            </div>
          ))}
        </div>
      ) : null}

      {review?.capability && (
        <div className="stack">
          <Typography display="block" variant="headline2" weight="bold">T2 회사 역량 분석</Typography>
          <CapabilityTab capability={review.capability} rfp={run.rfp} />
          {review.similar_projects_status ? (
            <div className="panel stack" style={{ gap: 8 }}>
              <Typography display="block" variant="headline2" weight="bold">과거 유사 사업 (Agent 3)</Typography>
              <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">
                최근 나라장터 ICT 용역 RFP와 사업 프로필(개요·목적·범위) 유사도를 비교한 후보입니다. 같은 사업이나 유사 실적 인정을 뜻하지 않으며, 낙찰 정보는 공고번호가 일치할 때만 표시합니다. 결과: {similarProjectTitle((review.similar_projects ?? []).length, review.similar_projects_status)}
              </Typography>
              {((review.similar_projects ?? []) as any[]).map((project) => (
                <div key={project.notice_id} className="stack" style={{ gap: 2 }}>
                  <Typography variant="label2" weight="bold">
                    {project.title} · {project.buyer} · 유사도 {Number(project.similarity).toFixed(2)}{project.same_project_suspected ? " · 동일 사업 재공고 의심" : ""}{project.rerank_label ? ` · AI 재정렬: ${project.rerank_label}` : ""}
                  </Typography>
                  <Typography variant="caption1">
                    {project.award ? `낙찰: ${project.award.bidwinnrNm} ${Number(project.award.sucsfbidAmt).toLocaleString("ko-KR")}원` : "낙찰 정보 없음(공고번호 일치 결과 없음)"}
                    {` · 공고 ${(project.related_notice_ids ?? [project.notice_id]).join(", ")}`}
                  </Typography>
                  {typeof project.notice_url === "string" && project.notice_url.startsWith("https://") ? (
                    <a href={project.notice_url} target="_blank" rel="noopener noreferrer">나라장터 공고 열기</a>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      )}

      {verification && (
      <details className="panel">
        <summary style={{ cursor: "pointer" }}><b>세부 근거 전체 보기</b> · 금액·참가자격·기간 항목별 원문 인용과 자동 확인 내역</summary>
        <div className="stack" style={{ marginTop: 12 }}>
      {Object.entries(verification.categories ?? {}).map(([key, category]: [string, any]) => (
        <div className="panel stack" style={{ gap: 10 }} key={key}>
          <div className="row">
            <Typography className="grow" variant="headline2" weight="bold">{LABELS[key] ?? key}</Typography>
            <StatusBadge label={STATUS[category.status] ?? category.status} tone={category.status === "confirmed" ? "Go" : "보류"} />
          </div>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">{category.coverage_note}</Typography>
          {(category.claims ?? []).map((claim: any, index: number) => (
            <details key={`${claim.field}-${index}`} className="panel" style={{ padding: 12 }}>
              <summary style={{ cursor: "pointer" }}>
                <b>{titleOf(key, String(claim.field ?? ""), claim)}</b> · {STATUS[claim.status] ?? claim.status}
                {claim.claim != null && typeof claim.claim !== "object" && !String(claim.field).startsWith("condition_") &&
                  ` · ${typeof claim.claim === "number" ? `${claim.claim.toLocaleString("ko-KR")}원` : String(claim.claim)}`}
              </summary>
              <div className="stack" style={{ gap: 8, marginTop: 12 }}>
                {(claim.checks ?? []).map((check: any) => (
                  <div key={check.check_id}>
                    <Typography variant="label2" weight="bold">{check.label} · {STATUS[check.status] ?? check.status}</Typography>
                    <Typography display="block" variant="body2">{check.detail}</Typography>
                  </div>
                ))}
                {(claim.citations ?? []).map((citation: any) => (
                  <details key={citation.chunk_id}>
                    <summary style={{ cursor: "pointer" }}>
                      원문 근거 · {citation.document_title} {citation.page ? `${citation.page}쪽` : citation.field_name ?? ""}
                      {citation.section && ` · ${citation.section}`}
                      {citation.page && <PageLink runId={run.id} page={citation.page}
                        pdfAvailable={isNotice(citation) ? !!noticeFile : !!run.files.pdf}
                        fileName={isNotice(citation) ? noticeFile ?? "notice.pdf" : "rfp.pdf"} />}
                    </summary>
                    <blockquote style={{ whiteSpace: "pre-wrap", margin: "8px 0", fontSize: 13 }}>{citation.quote}</blockquote>
                    {typeof citation.source_url === "string" && citation.source_url.startsWith("https://") ? (
                      <a href={citation.source_url} target="_blank" rel="noopener noreferrer">공고별 상세 링크 열기</a>
                    ) : null}
                    {typeof citation.api_source_url === "string" && citation.api_source_url.startsWith("https://") ? (
                      <div><a href={citation.api_source_url} target="_blank" rel="noopener noreferrer">API 출처 설명</a></div>
                    ) : null}
                  </details>
                ))}
                {(claim.unresolved_questions ?? []).map((question: string, i: number) => (
                  <Typography key={i} variant="caption1" color="semantic.foreground.cautionary.primary">확인 필요: {question}</Typography>
                ))}
              </div>
            </details>
          ))}
          {(category.scope_exclusions ?? []).length > 0 && (
            <details className="panel" style={{ padding: 12 }}>
              <summary style={{ cursor: "pointer" }}>
                참가자격 외 항목으로 분류한 후보 {category.scope_exclusions.length}건
              </summary>
              <div className="stack" style={{ gap: 8, marginTop: 12 }}>
                {category.scope_exclusions.map((item: any) => (
                  <div key={item.field}>
                    <Typography variant="label2" weight="bold">{item.item}</Typography>
                    {item.source_page && <PageLink runId={run.id} page={item.source_page} pdfAvailable={!!run.files.pdf} />}
                    <Typography display="block" variant="body2">{item.reason}</Typography>
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      ))}
        </div>
      </details>
      )}

      {review?.hitl?.thread_id && <ReviewMemoryPanel key={`memory-${run.id}`} runId={run.id} />}
      {audit && audit.history?.length > 0 && (
        <div className="panel stack" style={{ gap: 8 }}>
          <Typography variant="headline2" weight="bold">검토 이력</Typography>
          {audit.history.map((entry: any, index: number) => (
            <Typography key={`${entry.at}-${index}`} variant="body2">
              {entry.at} · {entry.role} · {entry.action} · {entry.reason || "사유 없음"}
            </Typography>
          ))}
        </div>
      )}
      {review?.hitl?.thread_id && <StateHistory key={`${run.id}-${audit?.history?.length ?? 0}`} runId={run.id} />}
    </div>
  );
}
