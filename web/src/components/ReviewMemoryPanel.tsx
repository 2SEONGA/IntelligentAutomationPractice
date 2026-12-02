import { useEffect, useState } from "react";
import { Typography } from "@montage-ui/core";
import { getReviewMemory } from "../api";
import type { ReviewMemory } from "../types";

const ACTION: Record<string, string> = { approve: "승인", edit: "수정", reject: "반려" };

/** M52 장기 메모리: 같은 수요기관(없으면 같은 공고)의 과거 담당자 검토. 참고만 하고 판정에는 쓰지 않는다. 없으면 표시하지 않는다. */
export default function ReviewMemoryPanel({ runId }: { runId: string }) {
  const [data, setData] = useState<{ scope: string | null; memories: ReviewMemory[] } | null>(null);

  useEffect(() => {
    getReviewMemory(runId).then(setData).catch(() => setData(null));
  }, [runId]);

  if (!data?.memories.length) return null;
  return (
    <div className="panel stack" style={{ gap: 8 }}>
      <Typography variant="headline2" weight="bold">과거 검토 메모 · {data.scope}</Typography>
      <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
        이전 실행에서 담당자가 남긴 검토 기록입니다(LangGraph Store 장기 메모리). 참고용이며 이번 판정에는 반영하지 않습니다.
      </Typography>
      {data.memories.map((memory) => (
        <div key={`${memory.run_id}-${memory.at}`} className="stack" style={{ gap: 2, borderLeft: "2px solid var(--line, #ddd)", paddingLeft: 10 }}>
          <Typography variant="label2" weight="bold">
            {memory.at.slice(0, 10)} · {ACTION[memory.action] ?? memory.action} · {memory.project_name ?? memory.notice_no ?? "사업명 없음"}
          </Typography>
          <Typography variant="body2">{memory.note || "사유 없음"}</Typography>
          <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
            {[
              memory.confirmed_budget_krw != null && `확인 사업금액 ${memory.confirmed_budget_krw.toLocaleString("ko-KR")}원`,
              Object.keys(memory.changed_fields).length > 0 && `수정 항목 ${Object.keys(memory.changed_fields).join(", ")}`,
              memory.issues.length > 0 && `당시 확인 필요: ${memory.issues.join(" / ")}`,
            ].filter(Boolean).join(" · ")}
          </Typography>
        </div>
      ))}
    </div>
  );
}
