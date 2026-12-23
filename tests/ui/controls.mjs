/**
 * 컨트롤 높이 · 세로 가운데 전수 조사 (TODO 455) — 겹침 조사(overlap.mjs)와 같은 자료 · 화면 · 연 상태(폼 · 창 · 메뉴)에서
 * ① 단추 · 고르기 상자 · 입력 칸의 높이가 294 의 두 단(일반 36 · 작게 28, 묶음 단추 안쪽 34)에서 벗어난 것
 * ② 한 줄(같은 부모의 직계 자식이 한 줄로 선 것)에 놓인 컨트롤 · 체크 · 단추 묶음의 세로 가운데가 2px 넘게 어긋난 것
 * ③ 한 줄에 높이가 섞인 것(36 칸 옆의 28 단추 — 456: 36 컨트롤과 같은 줄의 작은 단추는 36)을 센다.
 * 294 에서 "그대로" 로 둔 것(탭 · 표 머리 정렬 · 목록 줄 · 숫자 타일 · 별 · 제목 안 접기 · 맵)은 뺀다.
 *
 * 실행:  WIDTHS=900,1100,1440,1920 node tests/ui/controls.mjs [결과 폴더]   → 결과 폴더/ctl.json, 화면에 갈래별 건수 ({} 이면 깨끗)
 */
import { seedSummaries } from "./summaryseed.mjs";
import { createRequire } from "node:module";
import { spawn } from "node:child_process";
import { mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
const require = createRequire(import.meta.url);
import { fileURLToPath } from "node:url";
const { chromium } = (() => { for (const name of ["playwright", "/opt/node22/lib/node_modules/playwright", "/usr/lib/node_modules/playwright"]) { try { return require(name); } catch { /* 다음 */ } } throw new Error("playwright 를 찾지 못했습니다"); })();
const REPO = fileURLToPath(new URL("../..", import.meta.url));
const OUT = process.argv[2] || tmpdir();
const PORT = Number(process.env.UI_TEST_PORT || 8781);
const BASE = `http://127.0.0.1:${PORT}`;
const vault = await mkdtemp(join(tmpdir(), "audit-"));
const server = spawn(join(REPO, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python"), ["-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--port", String(PORT)],
  { cwd: REPO, env: { ...process.env, MD_MGMT_VAULT: vault, MD_MGMT_TODAY: "2026-11-09" }, stdio: "ignore" });
for (let i = 0; i < 80; i++) { try { await fetch(`${BASE}/api/meta`); break; } catch { await new Promise((r) => setTimeout(r, 300)); } }
const call = (m, p, b) => fetch(BASE + p, { method: m, headers: { "content-type": "application/json" }, body: b ? JSON.stringify(b) : undefined }).then(async (r) => { const t = await r.text(); try { return JSON.parse(t); } catch { return t; } });
const names = ["김민준", "이서연", "박도윤", "최지우", "정하준", "강서윤", "남궁예린아", "조은우"];
await call("PUT", "/api/people", { people: names.map((name) => ({ name })) });
const st = ["in_progress", "in_progress", "planned", "reviewing", "done", "on_hold", "dropped"];
const types = ["rnd", "smart", "improve", "rnd"];
const ids = [];
for (let i = 0; i < 22; i++) {
  const long = i % 5 === 0 ? " — 고온 고압 환경에서 장시간 운전 시 발생하는 열피로 균열 원인 분석과 개선안 도출" : "";
  const r = await call("POST", "/api/projects", { title: `과제 ${i + 1}${long}`, status: st[i % st.length], type: types[i % 4],
    owners: i % 6 === 0 ? [names[i % 8], names[(i + 3) % 8]] : [names[i % 8]], start_date: `2026-0${1 + (i % 8)}-01`, due_date: `2026-${String(2 + (i % 11)).padStart(2, "0")}-15`,
    effect_expected: i % 3 ? 2.5 : null, group: i % 4 ? "본부장 지시" : "주간 회의체", tags: i % 2 ? ["자동화", "품질"] : [] });
  if (r && r.id) ids.push(r.id);
}
for (let d = 1; d <= 6; d++) await call("POST", `/api/projects/${ids[0]}/entries`, { date: `2026-10-0${d}`, title: `${d}차 진행 — 설비 조건 변경 시험 결과 정리`, body: "## 내용\n\n" + "조건을 바꿔 가며 시험했다. ".repeat(12) + "\n\n## 계획\n\n다음 주 2차 시험\n" });
const draft = await call("POST", `/api/projects/${ids[0]}/reports/draft`, { report_date: "2026-11-03", audience: "전사 주요업무 보고" });
if (draft && draft.id) await call("POST", `/api/reports/${draft.id}/freeze`);
const draft2 = await call("POST", `/api/projects/${ids[0]}/reports/draft`, { report_date: "2026-11-10", audience: "팀 주간회의" });
for (let i = 0; i < 5; i++) await call("POST", "/api/intakes", { title: i === 0 ? "접수 — 생산 라인 비전 검사 불량 오검출 개선 요청 (품질팀 · 2공장 · 긴급)" : `접수 ${i + 1}` });
const intakes = await call("GET", "/api/intakes");
// 516 — 고른 상태를 열 자료: 메일 초안 둘 · 시작일 지난 예정 과제 하나
for (const [i, subject] of ["메일 초안 높이 점검 — 측정 결과 공유", "메일 초안 높이 점검 — 회의 안내"].entries()) {
  const eml = [`From: tester${i}@example.com`, "To: leader@example.com", `Subject: =?UTF-8?B?${Buffer.from(subject, "utf-8").toString("base64")}?=`,
    `Date: ${new Date().toUTCString()}`, `Message-ID: <ctl-${i}-${Date.now()}@example.com>`, "MIME-Version: 1.0", "Content-Type: text/plain; charset=utf-8", "", "본문", ""].join("\r\n");
  const form = new FormData(); form.append("file", new Blob([eml]), `ctl-${i}.eml`);
  await fetch(`${BASE}/api/mail-drafts/import`, { method: "POST", body: form });
}
await call("POST", "/api/projects", { title: "시작일 지난 예정 과제(점검)", status: "planned", start_date: "2026-01-05", owners: [names[0]] });
for (let i = 0; i < 4; i++) await call("POST", "/api/activities", { person: names[(i + 2) % 8], kind: "education", title: `다가오는 교육 ${i} — 품질 데이터 분석 실무`, date: `2026-11-${String(20 + i).padStart(2, "0")}` });
for (let i = 0; i < 16; i++) await call("POST", "/api/activities", { person: names[i % 8], kind: i % 3 ? "education" : "seminar", title: i % 4 ? `교육 ${i}` : "스마트 팩토리 데이터 분석 실무 과정 (심화 · 3일)", date: i < 3 ? `2026-11-${String(15 + i).padStart(2, "0")}` : `2026-${String(1 + (i % 10)).padStart(2, "0")}-1${i % 9}`, hours: i % 2 ? 8 : null, host: "한국생산성본부" });
await call("PUT", `/api/projects/${ids[0]}/contributions/${encodeURIComponent(names[0])}`, { role: "주관", part: "판정 기준 정리 — 고온 고압 설비의 장시간 운전 조건 비교", did: "- 불량 유형 재분류\n- 두 단계 판정 설계", result: "재검 월 30건 → 12건", skills: ["이미지 판정", "Python"] });
await call("POST", "/api/experiences/draft", { person: names[0], projects: [ids[0]] });
await call("POST", "/api/meetings", { person: names[1], date: "2026-10-20", title: "3분기 목표 점검", followups: ["교육 신청서 내기", "멘토 정하기"] });
const intakeId = Array.isArray(intakes) ? intakes[0]?.id : (intakes.items?.[0]?.id);
await seedSummaries(vault, await call("GET", `/api/projects/${ids[0]}/entries`));   // 524
const routes = [
  ["summaries", "#/summaries"],
  ["home", "#/"], ["home-status", "#/?tab=status"], ["intakes", "#/intakes"], ["intake", `#/intakes/${intakeId}`],
  ["projects", "#/projects"], ["board", "#/projects?view=board"], ["detail", `#/projects/${ids[0]}`], ["detail-long", `#/projects/${ids[5]}`],
  ["report-editor", `#/projects/${ids[0]}?report=${draft2?.id}`], ["roadmap", "#/roadmap"], ["reports", "#/reports"], ["history", "#/history"],
  ["skills", "#/skills"], ["skills-records", `#/skills?tab=records&person=${encodeURIComponent(names[1])}`], ["skills-meetings", `#/skills?tab=meetings&person=${encodeURIComponent(names[1])}`],
  ["person", `#/person/${encodeURIComponent(names[0])}`], ["experience", "#/experience/E-001"], ["experience-import", `#/experience-import/${encodeURIComponent(names[0])}`], ["experience-export", `#/experience-export/${encodeURIComponent(names[0])}`], ["search", `#/search?q=${encodeURIComponent("과제")}`], ["help", "#/help"],
  ...["", "class", "report", "forms", "backup", "check"].map((t) => [`settings-${t || "basic"}`, `#/settings${t ? `?tab=${t}` : ""}`]),
];
const AUDIT = () => {
  const vis = (el) => { if (el.closest("details:not([open]) > :not(summary)")) return false; const s = getComputedStyle(el); if (s.visibility === "hidden" || s.display === "none" || +s.opacity === 0) return false; const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const path = (el) => { const p = []; for (let e = el; e && e !== document.body && p.length < 3; e = e.parentElement) p.unshift(e.tagName.toLowerCase() + (e.className && typeof e.className === "string" ? "." + e.className.trim().split(/\s+/).slice(0, 2).join(".") : "")); return p.join(" > "); };
  const modal = document.querySelector(".modal-backdrop");
  const scope = modal ? [modal] : [document.querySelector("main"), document.querySelector(".app-header")].filter(Boolean);
  const SMALL = ".dash-fold, .dash-mini, .precheck-choice, button.small, .button-like.small, .copy-table, .button-link, .chip, .stat-chip, .dash-chip, .search-chip, .people-pill, .gap-chip, .like-button, .like-count";   // 514 B4 — 👍 는 틀 없는 작은 반응 단추(작게 28)
  const SKIP = ".report-open, .report-peek-row, .entry-fold, .mail-item-open, .week-pick, .ts-kpi, .dict-line, .star-toggle, [role=tab], .view-tab, .skills-tabs button, .tabs button, .sort-button, .linkish, .link-button, .textlink, .md-toolbar button, .ts-map *, .rm-track *, .month-hit, .tag-pick, .star, button.plain, .dict-row, summary, .nav a, .brand, .entry-toggle, .explain-toggle";
  const CTRL = "button, select, input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]):not([type=color]), a.button-like";
  const out = [];
  const seen = new Set();
  for (const root of scope) for (const el of root.querySelectorAll(CTRL)) {
    if (!vis(el) || el.closest(SKIP)) continue;
    if (el.closest("table tbody") && el.tagName === "BUTTON" && !el.matches(SMALL) && !el.className) continue;
    const h = Math.round(el.getBoundingClientRect().height * 10) / 10;
    const want = el.matches(SMALL) ? 28 : el.closest(".view-switch, .ts-map-range") ? 34 : 36;
    if (Math.abs(h - want) > 0.6 && !(el.matches(SMALL) && Math.abs(h - 36) <= 0.6)) {   // 456 — 36 줄의 작은 단추는 36
      const sig = `${el.tagName.toLowerCase()}${el.type && el.tagName === "INPUT" ? `[${el.type}]` : ""}.${(el.className || "").toString().trim().split(/\s+/).join(".")}`;
      const k = sig + "|" + h + "|" + path(el.parentElement);
      if (seen.has(k)) continue; seen.add(k);
      out.push({ kind: "높이", where: path(el), text: `${sig} ${h}px (기준 ${want})`, d: h - want });
    }
  }
  // 한 줄(같은 부모의 직계 자식) 안에서 컨트롤의 세로 가운데
  const ctrlRect = (child) => {
    if (child.matches?.("label") && child.querySelector("input[type=checkbox], input[type=radio]") && !child.querySelector(CTRL)) {
      const box = child.querySelector("input[type=checkbox], input[type=radio]"); return { r: box.getBoundingClientRect(), el: child, kind: "체크" };
    }
    // 테두리를 두른 묶음(보기 바꾸기 · 맵 기간)은 바깥 테두리째로(안쪽 34 + 테두리 = 36)
    if (child.matches?.(".view-switch, .ts-map-range")) return { r: child.getBoundingClientRect(), el: child, kind: "묶음" };
    if (child.matches?.(CTRL) || child.matches?.("input[type=checkbox]")) return { r: child.getBoundingClientRect(), el: child, kind: child.tagName.toLowerCase() };
    const inner = [...child.querySelectorAll(CTRL)].filter(vis);
    if (inner.length === 1 && !child.matches("table, ul, ol, .card, form, section, div.form-row")) return { r: inner[0].getBoundingClientRect(), el: inner[0], kind: inner[0].tagName.toLowerCase() + "(감쌈)" };
    // 한 줄로 늘어선 단추 묶음(빠른 기간 등) — 묶음 전체를 한 덩어리로
    if (inner.length >= 2 && inner.length <= 6 && !child.matches("table, ul, ol, .card, form, section, div.form-row")) {
      const rs = inner.map((e) => e.getBoundingClientRect());
      const top = Math.min(...rs.map((r) => r.top)), bottom = Math.max(...rs.map((r) => r.bottom));
      if (rs.every((r) => r.top < rs[0].bottom && r.bottom > rs[0].top)) return { r: { top, bottom }, el: child, kind: "묶음" };
    }
    return null;
  };
  const parents = new Set();
  for (const root of scope) for (const el of root.querySelectorAll(CTRL + ", input[type=checkbox]")) if (vis(el) && !el.closest(SKIP)) { if (el.parentElement) parents.add(el.parentElement); if (el.parentElement?.parentElement) parents.add(el.parentElement.parentElement); }
  for (const p of parents) {
    const d = getComputedStyle(p).display;
    if (!/flex|grid/.test(d) || getComputedStyle(p).flexDirection === "column") continue;
    if (p.closest("table, .ts-map, .rm-track, .md-toolbar")) continue;
    const items = [...p.children].filter(vis).map(ctrlRect).filter(Boolean).filter((x) => !x.el.closest(SKIP));
    if (items.length < 2) continue;
    items.sort((a, b) => a.r.top - b.r.top);
    const lines = [];
    for (const it of items) { const line = lines.find((L) => it.r.top < L.bottom && it.r.bottom > L.top); if (line) { line.items.push(it); line.top = Math.min(line.top, it.r.top); line.bottom = Math.max(line.bottom, it.r.bottom); } else lines.push({ top: it.r.top, bottom: it.r.bottom, items: [it] }); }
    for (const L of lines) {
      if (L.items.length < 2) continue;
      const cs = L.items.map((it) => (it.r.top + it.r.bottom) / 2);
      const spread = Math.max(...cs) - Math.min(...cs);
      // 456 — 한 줄에 높이가 섞였나(36 칸 옆의 28 단추 등). 체크 줄은 글줄이라 뺀다
      const hs = L.items.filter((it) => it.kind !== "체크" && !it.el.matches?.("input[type=checkbox], input[type=radio]")).map((it) => Math.round(it.r.bottom - it.r.top));
      if (hs.length >= 2 && Math.max(...hs) - Math.min(...hs) > 1) out.push({ kind: "섞인높이", where: path(p), text: L.items.filter((it) => it.kind !== "체크" && !it.el.matches?.("input[type=checkbox], input[type=radio]")).map((it, i) => `${it.kind}:${(it.el.innerText || it.el.value || it.el.getAttribute("aria-label") || it.el.placeholder || "").trim().slice(0, 10)}=${hs[i]}`).join(" "), d: Math.max(...hs) - Math.min(...hs) });
      if (spread > 2) out.push({ kind: "가운데", where: path(p), text: L.items.map((it, i) => `${it.kind}:${(it.el.innerText || it.el.value || it.el.getAttribute("aria-label") || "").trim().slice(0, 10)}@${Math.round(cs[i] - Math.min(...cs))}`).join(" "), d: Math.round(spread) });
    }
  }
  return out;
};
const actions = [
  ["projects+과제 추가", "#/projects", "과제 추가"], ["detail+기록 추가", `#/projects/${ids[0]}`, "기록 추가"], ["detail+개요 수정", `#/projects/${ids[0]}`, "수정"],
  ["detail+내보내기", `#/projects/${ids[0]}`, "내보내기"], ["detail+과제 정보 수정", `#/projects/${ids[0]}`, "과제 정보 수정"],
  ["skills+기록 추가", "#/skills", "기록 추가"], ["skills-meetings+면담 추가", `#/skills?tab=meetings&person=${encodeURIComponent(names[1])}`, "면담 추가"],
  ["intakes+접수 등록", "#/intakes", "접수 등록"], ["intake+체크리스트", `#/intakes/${intakeId}`, "체크리스트"], ["intake+승격", `#/intakes/${intakeId}`, "승격"],
  ["settings+사람 추가", "#/settings", "사람 추가"], ["home+나머지", "#/", "나머지"],
];
const browser = await chromium.launch();
const all = [];
for (const width of (process.env.WIDTHS || "1440").split(",").map(Number)) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.on("dialog", (d) => d.accept().catch(() => {}));
  for (const [name, hash] of routes) {
    await page.goto(`${BASE}/${hash}`); await page.waitForTimeout(1300);
    // 숨은 설명 펼치기는 하지 않는다 — 기본 화면 그대로
    const found = await page.evaluate(AUDIT);
    for (const f of found) all.push({ width, route: name, ...f });
  }
  for (const [name, hash, label] of actions) {
    await page.goto(`${BASE}/${hash}`); await page.reload(); await page.waitForTimeout(1300);
    const btn = (label === "수정" ? page.locator(".detail-left .card-head button", { hasText: /^수정$/ }) : page.getByRole("button", { name: new RegExp(label) })).first();
    if (!(await btn.count())) { all.push({ width, route: name, kind: "단추없음", where: label }); continue; }
    await btn.click().catch(() => {}); await page.waitForTimeout(700);
    for (const f of await page.evaluate(AUDIT)) all.push({ width, route: name, ...f });
  }
  // AI 로 정리 — 미리보기 · 칸 비교가 찬 상태 (TODO 258)
  await page.goto(`${BASE}/#/experience-import/${encodeURIComponent(names[0])}`); await page.reload(); await page.waitForTimeout(1300);
  await page.locator('textarea[aria-label="AI 응답"]').fill(await readFile(join(REPO, "backend/tests/fixtures/experience/continued.md"), "utf8"));
  await page.getByRole("button", { name: "읽기", exact: true }).click(); await page.waitForTimeout(1200);
  const first = page.locator(".import-block").first();
  await first.getByRole("radio", { name: "기존 경험에 이어서" }).check().catch(() => {}); await page.waitForTimeout(300);
  for (const button of await page.getByRole("button", { name: "펼치기" }).all()) await button.click().catch(() => {});
  await page.waitForTimeout(300);
  for (const f of await page.evaluate(AUDIT)) all.push({ width, route: "experience-import+미리보기", ...f });
  // 516 — 고른 상태 · 펼친 상태(전에는 열지 않아 고른 메일 막대의 [⋯] 높이를 놓쳤다)
  const states = [
    ["mail+메일 고름", "#/mail", async () => { await page.locator("[data-testid=mail-item] input[type=checkbox]").first().check(); }],
    ["mail+고름+⋯", "#/mail", async () => { await page.locator("[data-testid=mail-item] input[type=checkbox]").first().check(); await page.locator("[data-testid=mail-bulk-more]").click(); }],
    ["mail+초안 열기", "#/mail", async () => { await page.locator("[data-testid=mail-item] .mail-item-open").first().click(); }],
    ["summaries+열림", "#/summaries", async () => { await page.locator("[data-testid=summary-item] .mail-item-open").first().click(); await page.locator("[data-testid=summary-original]").waitFor({ timeout: 5000 }); }],
    ["projects+과제 고름", "#/projects?year=all", async () => { await page.locator("input[aria-label$=\" 고르기\"]:not([data-testid=pick-all])").first().check(); }],
    ["projects+주차별 엑셀", "#/projects", async () => { await page.locator("[data-testid=weekly-excel]").click(); await page.locator("[data-week]").first().waitFor({ timeout: 5000 }); }],
    ["home+시작일 지난 예정", "#/", async () => { await page.locator("[data-testid=home-start-due] li input[type=checkbox]").first().check(); await page.locator("[data-testid=start-due-move]").first().click(); }],
  ];
  for (const [name, hash, act] of states) {
    await page.goto(`${BASE}/${hash}`); await page.reload(); await page.waitForTimeout(1300);
    try { await act(); } catch { all.push({ width, route: name, kind: "상태못엶", where: name }); continue; }
    await page.waitForTimeout(500);
    for (const f of await page.evaluate(AUDIT)) all.push({ width, route: name, ...f });
  }
  await page.close();
}
const key = (f) => `${f.kind}|${f.route}|${f.where}|${f.text ?? ""}`;
const uniq = new Map(); for (const f of all) { const k = key(f); const u = uniq.get(k) || { ...f, widths: [] }; u.widths.push(f.width); uniq.set(k, u); }
const list = [...uniq.values()];
await writeFile(join(OUT, "ctl.json"), JSON.stringify(list, null, 1));
const byKind = {}; for (const f of list) byKind[f.kind] = (byKind[f.kind] || 0) + 1;
console.log(JSON.stringify(byKind));
await browser.close(); server.kill();
