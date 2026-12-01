/** T3 결과 제목. 검색 결과 없음과 검색 불가를 같은 0건으로 보이지 않게 한다. */
export function similarProjectTitle(count: number, searchStatus?: string | null): string {
  if (count > 0) return `유사 과거 사업 ${count}건`;
  if (searchStatus === "none_above_threshold") return "기준 이상 후보 0건";
  if (searchStatus?.startsWith("unavailable:") && searchStatus.includes("과거 사업 색인")) {
    return "검색 불가 · 과거 사업 색인 없음";
  }
  if (searchStatus?.startsWith("unavailable:")) return "검색 불가";
  if (searchStatus?.startsWith("not_run:")) return `검색 안 함 · ${searchStatus.slice("not_run:".length).trim()}`;
  // 이전 실행 결과처럼 검색 상태가 없는 데이터는 기존 제목을 유지한다.
  return "유사 과거 사업 0건";
}
