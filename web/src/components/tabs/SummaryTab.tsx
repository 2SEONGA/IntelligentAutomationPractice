import { Typography } from "@montage-ui/core";
import type { Report } from "../../types";
import { splitRationale } from "../../plainText";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="stack" style={{ gap: 8 }}>
      <Typography display="block" variant="headline2" weight="bold">{title}</Typography>
      {children}
    </section>
  );
}

const List = ({ items }: { items: string[] }) => (
  <ul className="aligned-list">
    {items.map((item, i) => <li key={i}><Typography variant="body2">{item}</Typography></li>)}
  </ul>
);

const KEY_TAGS = new Set(["결정적 이유", "판단하지 못한 조건", "마감 전 확보할 조건"]);

function Rationale({ lines }: { lines: string[] }) {
  return (
    <div className="table-scroll"><table className="data-table">
      <tbody>
        {lines.map((line, i) => {
          const { tag, text } = splitRationale(line);
          return (
            <tr key={i}>
              <td style={{ width: 190, verticalAlign: "top" }}>
                <Typography variant="label1" weight="bold"
                  color={KEY_TAGS.has(tag) ? "semantic.foreground.negative.primary" : "semantic.foreground.neutral.secondary"}>{tag || "—"}</Typography>
              </td>
              <td><Typography variant="body2">{text}</Typography></td>
            </tr>
          );
        })}
      </tbody>
    </table></div>
  );
}

export default function SummaryTab({ report }: { report: Report }) {
  return (
    <div className="panel stack" style={{ gap: 24 }}>
      <Section title="요약">
        <Typography display="block" variant="body1">{report.executive_summary}</Typography>
        {report.preliminary && (
          <Typography display="block" variant="caption1" color="semantic.foreground.neutral.secondary">
            핵심정보 검증 단계에서 멈춘 검토라 회사 역량·유사 사업 분석 없이 공고 문서와 회사 정보만으로 낸 판정이에요.
          </Typography>
        )}
      </Section>
      {(report.decision_rationale ?? []).length > 0 && (
        <Section title="판정 근거 — 왜 이 결론인가"><Rationale lines={report.decision_rationale!} /></Section>
      )}
      {report.next_actions.length > 0 && (
        <div className="next-actions">
          <Section title="다음 할 일"><List items={report.next_actions} /></Section>
        </div>
      )}
      <Section title="핵심 발견">
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th style={{ width: 160 }}>주제</th><th>평가</th><th>조치</th></tr></thead>
          <tbody>
            {report.key_findings.map((finding, i) => (
              <tr key={i}>
                <td><Typography variant="label1" weight="bold">{finding.topic}</Typography></td>
                <td><Typography variant="body2">{finding.assessment}</Typography></td>
                <td><Typography variant="body2" color="semantic.foreground.neutral.secondary">{finding.action ?? "—"}</Typography></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </Section>
      <Section title="입찰 조건"><List items={report.bid_conditions} /></Section>
    </div>
  );
}
