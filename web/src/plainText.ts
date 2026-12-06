// 보고서·분석 결과 문구를 화면에 맞게 나누는 도우미.

/** "[결정적 이유] …" → 태그와 내용. */
export function splitRationale(line: string): { tag: string; text: string } {
  const m = /^\[([^\]]+)\]\s*([\s\S]*)$/.exec(line);
  return m ? { tag: m[1], text: m[2] } : { tag: "", text: line };
}

/** "A; B; A; C" 같은 이어 붙인 확인 문구를 문장 단위로 나누고 중복을 없앤다. */
export function splitChecks(text: string): string[] {
  return [...new Set((text || "").split(/;\s*|\n+/).map((s) => s.trim()).filter(Boolean))];
}
