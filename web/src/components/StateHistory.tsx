import { useState } from "react";
import { Typography } from "@montage-ui/core";
import { getStateHistory } from "../api";
import type { StateHistoryEntry } from "../types";
import StatusBadge from "./StatusBadge";

/** M3 Time Travel(읽기 전용): 저장된 LangGraph checkpoint를 단계 순서대로 보여준다. 펼칠 때 한 번 불러온다. */
export default function StateHistory({ runId }: { runId: string }) {
  const [entries, setEntries] = useState<StateHistoryEntry[] | null>(null);
  const [error, setError] = useState("");

  const load = async () => {
    if (entries || error) return;
    try {
      setEntries((await getStateHistory(runId)).entries);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <details className="panel" style={{ padding: 12 }} onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && load()}>
      <summary style={{ cursor: "pointer" }}>
        <Typography variant="headline2" weight="bold">단계별 상태 기록 (LangGraph checkpoint)</Typography>
      </summary>
      <div className="stack" style={{ gap: 8, marginTop: 12 }}>
        <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
          노드가 끝날 때마다 저장된 상태입니다. 담당자 검토에서 멈춘 지점과 승인 뒤 이어진 단계, 단계마다 추가·변경된 값을 확인할 수 있습니다.
        </Typography>
        {error && <Typography variant="body2" color="semantic.foreground.negative.primary">{error}</Typography>}
        {!entries && !error && <Typography variant="body2">불러오는 중…</Typography>}
        {entries?.map((entry) => (
          <div key={entry.checkpoint_id} className="stack" style={{ gap: 2, borderLeft: "2px solid var(--line, #ddd)", paddingLeft: 10 }}>
            <Typography variant="label2" weight="bold">
              {entry.step}. {entry.completed.join(", ")} 완료
              {entry.next.length > 0 ? ` → ${entry.next.join(", ")}` : " → 종료"}
              {" "}
              {entry.paused && <StatusBadge label="담당자 검토 대기" tone="보류" />}
            </Typography>
            <Typography variant="caption1" color="semantic.foreground.neutral.secondary">
              {new Date(entry.at).toLocaleTimeString("ko-KR")}
              {entry.decision ? ` · 판정 ${entry.decision}` : ""}
              {entry.added_keys.length > 0 ? ` · 추가 ${entry.added_keys.join(", ")}` : ""}
              {entry.changed_keys.length > 0 ? ` · 변경 ${entry.changed_keys.join(", ")}` : ""}
            </Typography>
          </div>
        ))}
      </div>
    </details>
  );
}
