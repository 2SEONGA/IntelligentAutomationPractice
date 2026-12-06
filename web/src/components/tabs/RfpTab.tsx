import { Typography } from "@montage-ui/core";
import PageLink from "../PageLink";
import StatusBadge from "../StatusBadge";

// 제안요청서 분석: AI가 PDF에서 읽은 기본 정보와 요구사항 목록.
const FIELDS: [string, string][] = [
  ["project_name", "사업명"], ["procuring_entity", "발주기관"], ["demanding_entity", "수요기관"], ["notice_number", "공고번호"],
  ["budget_krw", "사업금액"], ["estimated_price_krw", "추정가격"], ["contract_period", "계약기간"], ["contract_method", "계약방법"],
  ["evaluation_method", "평가방법"], ["joint_venture_policy", "공동수급"], ["proposal_deadline", "제안서 마감"], ["bid_deadline", "입찰 마감"],
];
// 제안요청서에는 보통 없고 입찰공고문에 있는 항목
const NOTICE_FIELDS = new Set(["procuring_entity", "notice_number", "estimated_price_krw", "contract_method", "proposal_deadline", "bid_deadline"]);
const MANDATORY: Record<string, string> = { 필수: "필수", 선택: "선택", "확인 필요": "필수 여부 불분명" };

const show = (value: unknown) => (typeof value === "number" ? `${value.toLocaleString("ko-KR")}원` : String(value));

type Props = { rfp: Record<string, any>; runId: string; pdfAvailable: boolean; noticeProvided?: boolean };

export default function RfpTab({ rfp, runId, pdfAvailable, noticeProvided }: Props) {
  const basic = rfp.basic_info ?? {};
  const gate = rfp.quality_gate ?? {};
  const requirements: any[] = rfp.requirements ?? [];
  const mandatory = requirements.filter((r) => r.mandatory_status === "필수").length;
  const categories = [...new Set(requirements.map((r) => r.category))];
  const rfpOnly = noticeProvided === false || rfp.analysis_scope === "rfp_only";
  return (
    <div className="stack">
      <div className="panel stack" style={{ gap: 12 }}>
        <div className="row">
          <Typography className="grow" variant="headline2" weight="bold">문서에서 읽은 기본 정보</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">PDF 글자 읽기</Typography>
          <StatusBadge label={gate.status === "passed" ? "정상" : "일부 못 읽음"} tone={gate.status === "passed" ? "Go" : "보류"} />
        </div>
        <Typography variant="body2" color="semantic.foreground.neutral.secondary">
          AI가 PDF에서 읽어 낸 값이에요. 쪽 번호를 누르면 원문이 열려요. '문서에서 찾지 못함'은 이 문서에 값이 없거나 읽지 못했다는 뜻이에요.
          {rfpOnly ? " 공고번호·발주기관·마감일은 보통 입찰공고문에 있어서, 입찰공고문을 추가하면 채워져요." : ""}
        </Typography>
        <table className="data-table">
          <tbody>
            {FIELDS.map(([key, label]) => {
              const field = basic[key] ?? {};
              return (
                <tr key={key}>
                  <th style={{ width: 140 }}>{label}</th>
                  <td>{field.value == null
                    ? <Typography variant="body2" color="semantic.foreground.cautionary.primary">
                        문서에서 찾지 못함{rfpOnly && NOTICE_FIELDS.has(key) ? " · 입찰공고문에 있는 항목" : ""}
                      </Typography>
                    : <Typography variant="body2">{show(field.value)}</Typography>}</td>
                  <td style={{ width: 80 }}><PageLink runId={runId} page={field.source_page} pdfAvailable={pdfAvailable} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="panel stack" style={{ gap: 12 }}>
        <Typography display="block" variant="headline2" weight="bold">제안요청서 요구사항 {requirements.length}건</Typography>
        <Typography variant="body2" color="semantic.foreground.neutral.secondary">
          발주기관이 이 사업에서 해 달라고 한 일이에요. 필수 {mandatory}건{categories.length ? ` · 분류: ${categories.join(", ")}` : ""}.
          '역량 매칭' 탭에서 이 요구사항마다 회사가 해 본 적이 있는지 맞춰 봐요.
        </Typography>
        <div className="table-scroll"><table className="data-table">
          <thead><tr><th>요구사항</th><th style={{ width: 140 }}>분류</th><th style={{ width: 110 }}>필수 여부</th><th style={{ width: 70 }}>원문</th></tr></thead>
          <tbody>
            {requirements.map((req, i) => (
              <tr key={`${i}-${req.id}`}>
                <td>
                  <Typography display="block" variant="body2">{req.name}</Typography>
                  <Typography variant="caption1" color="semantic.foreground.neutral.tertiary">{req.id}</Typography>
                </td>
                <td><Typography variant="label2">{req.category}</Typography></td>
                <td><Typography variant="label2" color="semantic.foreground.neutral.secondary">{MANDATORY[req.mandatory_status] ?? req.mandatory_status}</Typography></td>
                <td><PageLink runId={runId} page={req.evidence?.[0]?.pdf_page} pdfAvailable={pdfAvailable} /></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </div>
    </div>
  );
}
