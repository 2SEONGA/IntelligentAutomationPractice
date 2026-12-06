import { SectionMessage, Typography } from "@montage-ui/core";
import type { RunDetail } from "../types";
import { amountRatio, eok, scoreText, toneOf } from "../summary";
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
        <Card label="판정 (체크리스트 기준)">
          <Typography display="block" variant="title2" weight="bold" color={TONE_COLOR[tone]}>
            {report.decision_status}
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
          <Typography display="block" variant="title2" weight="bold">{summary.knockout_passed} / {summary.required_total ?? 4}</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {summary.knockout_result === "통과" ? "모두 충족" : summary.knockout_result === "No-Go" ? "미충족 항목 있음" : "담당자 확인 필요 항목 있음"}
          </Typography>
        </Card>
        <Card label="체크리스트 2단계 · 점수">
          <Typography display="block" variant="title2" weight="bold">{scoreText(summary)}</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {summary.undetermined > 0 ? `확인 필요 ${summary.undetermined}개는 점수에서 제외 · ` : ""}6점 이상 Go · 4~5점 검토
          </Typography>
        </Card>
      </div>
      {summary.knockout_result === "보류" && (summary.hold_actions?.length ?? 0) > 0 && (
        <SectionMessage variant="cautionary"
          description={[...(summary.hold_actions ?? []),
            ...(summary.expected_if_confirmed ? [`모두 충족으로 확인되면 예상 권고: ${summary.expected_if_confirmed}`] : [])].join("\n")}>
          필수 참가 조건을 확인하면 보류가 풀려요
        </SectionMessage>
      )}
      {report.generated_decision_status && (
        <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
          보고서 생성 당시 판정은 '{report.generated_decision_status}'였어요. 담당자 수정·기준 변경을 반영한 현재 체크리스트 판정을 보여줍니다.
        </Typography>
      )}
    </>
  );
}
