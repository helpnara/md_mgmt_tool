/** 524 — 점검용 정리본을 데이터 폴더에 바로 적는다(LLM 없이 [긴 일지 정리] 화면을 채운다). 열쇠는 entry_summaries.key_of 와 같다. */
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

export async function seedSummaries(vault, entries) {
  const items = {};
  entries.forEach((entry, i) => {
    const key = createHash("sha1").update([entry.project_id, entry.date, (entry.body ?? "").trim()].join("\0"), "utf-8").digest("hex").slice(0, 20);
    items[key] = { state: i === 1 ? "failed" : "ready", error: i === 1 ? "LLM 서버가 응답하지 않습니다." : null, at: "2026-11-09T07:10", seconds: 120, tries: 1,
      text: i === 1 ? "" : "- 목적 : 원단위를 낮춰 원가를 절감\n- 내용 : 조건을 바꿔 가며 시험\n  - 온도 3수준, 압력 2수준\n- 계획 : 다음 주 재측정" };
  });
  await mkdir(join(vault, ".entry-summaries"), { recursive: true });
  await writeFile(join(vault, ".entry-summaries", "summaries.json"), JSON.stringify({ auto: true, items }));
}
