/** 458 — AI 요약 프롬프트의 서식(보고 체계: 팀이 실 주요업무 → 실이 고른 안건이 본부 → 본부에서 전사). */
export const AI_LEVELS = [
  { key: "sil", label: "실 주요업무" },
  { key: "bonbu", label: "본부 주요업무" },
  { key: "jeonsa", label: "전사 주요업무" },
] as const;
export type AiLevel = (typeof AI_LEVELS)[number]["key"];
export const isAiLevel = (value: string | null): value is AiLevel => AI_LEVELS.some((level) => level.key === value);
/** 설정 칸 이름 — 실은 예전 두 칸 그대로 */
export const aiKey = (level: AiLevel, part: "prefix" | "suffix") =>
  (level === "sil" ? `ai_prompt_${part}` : `ai_prompt_${level}_${part}`) as `ai_prompt_${string}`;
