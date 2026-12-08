import { useEffect, useState } from "react";
import { api } from "./api";
import type { SkillEntry } from "./types";
import { axisLabel } from "./util";

/**
 * 421 — 역량 · 보유 기술 이름을 고르는 자리(육성 목표 · 승계 계획 · 면담 → 계획 · 목표 vs 지금 · 정리함)가 함께 쓰는 사전.
 * 409 의 찾아 고르기 칸(`SkillTagInput`)은 역량 사전 모양(축 · 이름 · 같은 말 · 중분류)을 받는다 — 보유 기술은 층을 중분류 자리에 넣고
 * 축은 비워 둔다(`describe` 가 "보유 기술 · 층" 으로 적는다). 한 번 읽은 사전은 화면을 옮겨도 다시 읽지 않는다(사전을 고치면 새로고침).
 */
export interface PickDicts {
  skills: SkillEntry[];
  tools: SkillEntry[];
  /** "축|이름" · 보유 기술 이름 → 쓰는 경험 수(비었을 때 "많이 쓰는 것" 순서) */
  skillUse: Record<string, number>;
  toolUse: Record<string, number>;
}

let cached: Promise<PickDicts> | null = null;

export function loadPickDicts(): Promise<PickDicts> {
  if (!cached) {
    cached = Promise.all([api.experienceSkills(), api.experienceTools()]).then(([s, t]) => ({
      skills: s.dictionary,
      tools: t.dictionary.map((e) => ({ axis: "" as SkillEntry["axis"], name: e.name, aliases: e.aliases ?? [], group: e.layer ?? "" })),
      skillUse: s.usage ?? {},
      toolUse: t.usage ?? {},
    })).catch((error) => { cached = null; throw error; });
  }
  return cached;
}

export function usePickDicts(on = true): PickDicts | null {
  const [dicts, setDicts] = useState<PickDicts | null>(null);
  useEffect(() => {
    if (!on || dicts) return;
    loadPickDicts().then(setDicts).catch(() => setDicts({ skills: [], tools: [], skillUse: {}, toolUse: {} }));
  }, [on, dicts]);
  return dicts;
}

export const describeSkill = (e: SkillEntry) => `${axisLabel(e.axis)}${e.group ? ` · ${e.group}` : ""}`;
export const describeTool = (e: SkillEntry) => `보유 기술${e.group ? ` · ${e.group}` : ""}`;

/** 비었을 때 보일 것 — 먼저 `first`(자리마다 고른 이름) 그다음 팀에서 많이 쓰는 순. 이미 쓴 이름은 뺀다 */
export function hintsFrom(list: SkillEntry[], use: Record<string, number>, first: string[] = [], taken: string[] = [], tools = false): SkillEntry[] {
  const out: SkillEntry[] = [];
  const skip = new Set(taken.map((n) => n.trim()).filter(Boolean));
  const add = (e: SkillEntry | undefined) => { if (e && !skip.has(e.name) && !out.includes(e)) out.push(e); };
  for (const name of first) add(list.find((e) => e.name === name));
  const count = (e: SkillEntry) => (tools ? use[e.name] : use[`${e.axis}|${e.name}`]) ?? 0;
  [...list].sort((a, b) => count(b) - count(a)).forEach(add);
  return out.slice(0, 8);
}
