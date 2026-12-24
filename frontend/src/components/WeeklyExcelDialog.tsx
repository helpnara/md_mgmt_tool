import { useEffect, useState } from "react";
import { api } from "../api";
import { projectLink } from "../nav";
import type { EntrySummaryListing, ExcelWeek } from "../types";
import Modal from "./Modal";

const md = (day: string) => `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`;
const addDays = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 86400000).toISOString().slice(0, 10);

/**
 * 518 · 520 — 진행일지를 과제 × 주차 엑셀로 내려받기. 연도를 고르고 주를 하나부터 여럿까지 고른다(달 이름을 누르면 그 달 모두).
 * 고른 주에 "확인필요" 로 나올 일지가 있으면 미리 보여, 열어서 고치거나 엑셀에서 채우게 한다. 서버 · 팀장 PC 만(막는 것은 서버).
 */
export default function WeeklyExcelDialog({ onClose }: { onClose: () => void }) {
  const [years, setYears] = useState<number[] | null>(null);
  const [year, setYear] = useState("");
  const [weeks, setWeeks] = useState<ExcelWeek[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [llm, setLlm] = useState<EntrySummaryListing | null>(null);   // 524
  const [asked, setAsked] = useState<string | null>(null);

  useEffect(() => {
    api.weeklyExcelYears().then((data) => {
      setYears(data.years);
      setYear(data.years.length ? String(data.years[0]) : "");
    }).catch((err: Error) => setError(err.message));
    api.entrySummaries().then(setLlm).catch(() => setLlm(null));
  }, []);
  useEffect(() => {
    if (!year) return;
    let stop = false;
    setWeeks(null);
    setError(null);
    api.weeklyExcelWeeks(year).then((data) => {
      if (stop) return;
      setWeeks(data.weeks);
      // 처음에는 일지가 있는 가장 최근 주 하나 — 주마다 내려받아 보완하는 쓰임
      const latest = [...data.weeks].reverse().find((week) => week.entries + week.reports > 0);
      setPicked(new Set(latest ? [latest.monday] : []));
    }).catch((err: Error) => { if (!stop) setError(err.message); });
    return () => { stop = true; };
  }, [year]);

  const list = weeks ?? [];
  const months = [...new Set(list.map((week) => week.month))].reverse();
  const chosen = list.filter((week) => picked.has(week.monday));
  const entries = chosen.reduce((sum, week) => sum + week.entries, 0);
  const reports = chosen.reduce((sum, week) => sum + week.reports, 0);
  const checks = chosen.flatMap((week) => week.checks);
  const byAi = chosen.reduce((sum, week) => sum + week.ai, 0);
  const pick = (days: string[], on: boolean) => setPicked((now) => {
    const next = new Set(now);
    for (const day of days) { if (on) next.add(day); else next.delete(day); }
    return next;
  });
  const only = (days: string[]) => setPicked(new Set(days));
  // 주의 끝(올해면 이번 주)에서 센다 — 지난해를 고르면 "이번 주" 는 뜻이 없어 숨긴다
  const today = new Date();
  const local = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const thisWeek = list.find((week) => week.monday <= local && local <= week.sunday);
  const lastWeek = thisWeek && list.find((week) => week.monday === addDays(thisWeek.monday, -7));

  const download = () => {
    const link = document.createElement("a");
    const all = chosen.length === list.length;
    link.href = `/api/weekly-excel?year=${year}${all ? "" : `&weeks=${chosen.map((week) => week.monday).join(",")}`}`;
    link.download = "";
    document.body.append(link);
    link.click();
    link.remove();
  };

  return (
    <Modal label="주차별 엑셀" onClose={onClose} className="name-dialog weekly-excel" testId="weekly-excel-dialog">
      <h2>주차별 엑셀</h2>
      <p className="hint">
        고른 주의 과제가 한 줄씩, 주차마다 한 칸씩 들어갑니다. 그 주에 <b>확정한 보고</b>가 있으면 진행일지 대신 보고 하나만 넣습니다. 한 칸은 ○ [팀명] 과제명(w/유관부서, 월) 하나로 합치고, 글은 <b>배경 · 목적 · 내용 · 진행 · 계획</b>으로 모읍니다. 첨부와 메일 인사말은 뺍니다.
        한 칸(열 너비 155 · 글자 14 · 20줄)에 다 안 들어가면 들어가는 만큼 채우고, 마지막 줄에 붉은 글씨로 <b>확인필요 — 이하 '원문' 시트 00번</b>이라고 적습니다.
      </p>
      {error && <p className="error">{error}</p>}
      {years?.length === 0 && <p className="muted">아직 진행일지가 없어 내려받을 것이 없습니다.</p>}
      {years && years.length > 0 && (
        <div className="weekly-excel-tools">
          <label className="inline-label">연도
            <select value={year} data-testid="weekly-excel-year" onChange={(event) => setYear(event.target.value)}>
              {years.map((item) => <option key={item} value={item}>{item}년</option>)}
            </select>
          </label>
          <span className="grow" />
          {thisWeek && <button type="button" className="ghost" onClick={() => only([thisWeek.monday])}>이번 주</button>}
          {lastWeek && <button type="button" className="ghost" onClick={() => only([lastWeek.monday])}>지난주</button>}
          <button type="button" className="ghost" data-testid="weekly-excel-all" disabled={list.length === 0} onClick={() => only(list.map((week) => week.monday))}>모두 선택</button>
          <button type="button" className="ghost" disabled={picked.size === 0} onClick={() => only([])}>선택 해제</button>
        </div>
      )}
      {weeks === null && !error && years?.length !== 0 && <p className="muted loading-line" role="status">불러오는 중…</p>}
      {list.length > 0 && (
        <div className="weekly-excel-months" data-testid="weekly-excel-weeks">
          {months.map((month) => {
            const mine = list.filter((week) => week.month === month);
            const full = mine.every((week) => picked.has(week.monday));
            return (
              <div key={month} className="weekly-excel-month" role="group" aria-label={`${month}월`}>
                <button type="button" className="link-button" title={full ? `${month}월 선택 해제` : `${month}월 모두 선택`} onClick={() => pick(mine.map((week) => week.monday), !full)}>{month}월</button>
                {mine.map((week) => (
                  <button key={week.monday} type="button" className={`week-pick${picked.has(week.monday) ? " on" : ""}${week.entries + week.reports ? "" : " none"}`}
                    aria-pressed={picked.has(week.monday)} data-week={week.monday} onClick={() => pick([week.monday], !picked.has(week.monday))}>
                    <b>{week.nth}주차</b>
                    <span>{md(week.monday)} ~ {md(week.sunday)}</span>
                    <span>{week.entries + week.reports ? [week.entries && `일지 ${week.entries}`, week.reports && `보고 ${week.reports}`].filter(Boolean).join(" · ") : "없음"}</span>
                    {week.checks.length > 0 && <span className="week-check">확인필요 {week.checks.length}</span>}
                  </button>
                ))}
              </div>
            );
          })}
        </div>
      )}
      {checks.length > 0 && (
        <details className="weekly-excel-checks" data-testid="weekly-excel-checks">
          <summary>고른 주의 확인필요 {checks.length}건 — 진행일지에 <b>## 요약</b>을 적거나 <b>○ [팀명] 업무명</b> 양식으로 쓰면 빠집니다</summary>
          <ul>
            {checks.map((item) => (
              <li key={item.report_id ? `r${item.report_id}` : item.entry_id}>
                <a href={projectLink(item.project_id, item.report_id ? { report: item.report_id } : { entry: item.entry_id ?? undefined })} target="_blank" rel="noreferrer">{md(item.date)} {item.title}{item.report_id ? " (보고)" : ""}</a>
                <span className="muted"> · {item.project_title}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {/* 524 — 사내 LLM 정리본: 아직 일지에 넣지 않았으면 "(AI 정리)" 로 나간다 */}
      {(llm?.llm || byAi > 0) && (
        <div className="weekly-excel-ai" data-testid="weekly-excel-ai">
          <span className="muted">{asked ?? (byAi ? `확인 전인 정리본 ${byAi}건은 (AI 정리)로 표시됩니다` : "긴 일지는 사내 LLM 이 차례로 정리합니다(한 건에 몇 분)")}</span>
          <span className="grow" />
          {llm?.llm && checks.some((item) => item.entry_id) && !asked && (
            <button type="button" className="ghost small" data-testid="weekly-excel-ai-run" onClick={() => {
              api.runEntrySummaries(chosen.map((week) => week.monday)).then((data) => setAsked(`${data.total}건을 정리하기 시작했습니다`)).catch((err: Error) => setAsked(err.message));
            }}>고른 주 지금 정리</button>
          )}
          <a href="#/summaries" data-testid="weekly-excel-ai-open" onClick={onClose}>긴 일지 정리 →</a>
        </div>
      )}
      <div className="form-actions">
        {weeks && <span className="muted weekly-excel-sum" data-testid="weekly-excel-sum">{chosen.length ? `${chosen.length}주 선택 · 일지 ${entries}건${reports ? ` · 보고 ${reports}건` : ""}` : "주를 골라 주세요"}</span>}
        <button type="button" className="ghost" onClick={onClose}>닫기</button>
        <button type="button" className="primary" data-testid="weekly-excel-download" disabled={entries + reports === 0} onClick={download}>내려받기</button>
      </div>
    </Modal>
  );
}
