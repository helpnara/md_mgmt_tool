import { useCallback, useEffect, useState, useRef } from "react";
import { FileText } from "lucide-react";
import { api } from "../api";
import { renderMarkdown } from "../markdown";
import { isManager } from "../me";
import { projectLink } from "../nav";
import { notifyError, notifyInfo } from "../notify";
import { isReadonly } from "../readonly";
import type { EntrySummaryListing } from "../types";
import EmptyState from "./EmptyState";
import IconTitle from "./IconTitle";

const SKIP_HINT = "원문이 이미 잘 정리되어 있을 때 — 확인필요에서 빠지고, 엑셀에는 원문이 칸에 들어가는 만큼 들어갑니다. 일지는 바뀌지 않습니다";

/**
 * 524 — 사내 LLM 이 미리 정리해 둔 긴 진행일지를 원문과 나란히 보고, 고쳐서 일지 맨 위(`## 요약`)에 넣는다.
 * 넣기 전에는 일지 파일이 그대로다. 서버 · 팀장 PC 만(막는 것은 서버).
 */
export default function EntrySummaries() {
  // 팀장 확인 화면 — 서버가 막지만, 팀원이 주소로 열어도 오류 대신 안내를 보인다
  if (!isManager() || isReadonly()) return <EmptyState icon={FileText} testId="summaries-denied">긴 일지 정리는 서버 PC 와 팀장 PC 에서만 볼 수 있습니다.</EmptyState>;
  return <Review />;
}

function Review() {
  const [data, setData] = useState<EntrySummaryListing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [original, setOriginal] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api.entrySummaries()
    .then((next) => { setData(next); setError(null); return next; })
    .catch((err: Error) => { setError(err.message); return null; }), []);
  useEffect(() => { void load(); }, [load]);
  const running = Boolean(data?.job.running);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void load(), 4000);
    return () => window.clearInterval(timer);
  }, [running, load]);

  const items = data?.items ?? [];
  const ready = items.filter((item) => item.state === "ready");
  const chosen = ready.filter((item) => picked.has(item.key));
  const current = items.find((item) => item.key === open);
  const dirty = Boolean(current && text !== current.text);

  async function show(key: string | null, from = items) {
    const item = from.find((one) => one.key === key);
    setOpen(item ? item.key : null);
    setText(item?.text ?? "");
    setOriginal(null);
    if (!item) return;
    try {
      const got = await api.entrySummaryOriginal(item.key);
      setOriginal(got.body);
    } catch (err) { notifyError((err as Error).message); void load(); }
  }

  /** 고친 글을 잃지 않게 — 다른 건을 열거나 칸을 벗어나면 적어 둔다 */
  const keeping = useRef<Promise<void> | null>(null);
  function keep(): Promise<void> {
    if (keeping.current) return keeping.current;
    if (!current || !dirty || !text.trim()) return Promise.resolve();
    const work = (async () => {
      try { await api.keepEntrySummary(current.key, text); await load(); } catch (err) { notifyError((err as Error).message); }
    })().finally(() => { keeping.current = null; });
    keeping.current = work;
    return work;
  }

  async function run(work: () => Promise<unknown>, done?: string) {
    setBusy(true);
    // 534 — 고치던 칸에서 바로 버튼을 누르면 적어 두기(칸을 벗어남)와 넣기가 함께 가서, 넣기가 먼저 끝나면 엉뚱한 오류가 떴다
    await keeping.current;
    try { await work(); if (done) notifyInfo(done); return true; } catch (err) { notifyError((err as Error).message); return false; } finally { setBusy(false); }
  }

  /** 531 — 처리한 건이 목록에서 빠지면 바로 아래 것을 연다(없으면 바로 위 것). 넣기 · 원문 그대로 쓰기 · 다시 정리가 모두 같다 */
  async function moveOn(done: string[]) {
    const next = await load();
    if (!open || !done.includes(open)) return;          // 보고 있던 건은 그대로 — 고치던 글도
    const at = items.findIndex((item) => item.key === open);
    const rest = next?.items ?? [];
    const left = [...items.slice(at + 1), ...items.slice(0, at).reverse()].find((item) => !done.includes(item.key) && rest.some((one) => one.key === item.key));
    await show(left?.key ?? null, rest);
  }

  async function insertOne() {
    if (!current) return;
    if (!await run(() => api.insertEntrySummary(current.key, text), "진행일지 맨 위에 요약을 넣었습니다.")) return;
    await moveOn([current.key]);
  }

  async function insertPicked() {
    const done: string[] = [];
    await run(async () => {
      for (const item of chosen) { await api.insertEntrySummary(item.key, item.key === open ? text : undefined); done.push(item.key); }
    });
    if (done.length) notifyInfo(`${done.length}건을 진행일지에 넣었습니다.`);
    setPicked(new Set());
    await moveOn(done);
  }

  async function skip(keys: string[]) {
    if (!await run(() => api.skipEntrySummaries(keys), `${keys.length}건은 원문을 그대로 씁니다. 확인필요에서 뺐습니다.`)) return;
    setPicked(new Set());
    await moveOn(keys);
  }

  const job = data?.job;
  return (
    <section className="entry-summaries" data-testid="entry-summaries">
      <div className="page-head with-action">
        <div>
          <h1><IconTitle icon={FileText}>긴 일지 정리</IconTitle></h1>
          <p className="page-desc hint">주차별 엑셀에 넣기에 너무 긴 진행일지를 사내 LLM 이 팀 양식으로 정리해 둡니다. 원문과 견주어 확인하고 일지 맨 위에 넣으세요. 원문이 이미 잘 정리되어 있으면 [원문 그대로 쓰기]를 누르세요. 넣기 전에는 일지가 바뀌지 않습니다.</p>
        </div>
        <div className="page-head-buttons">
          {running
            ? <button type="button" className="ghost" data-testid="summaries-stop" onClick={() => void run(() => api.stopEntrySummaries(), "하던 한 건을 마치면 멈춥니다.")}>멈추기</button>
            : <button type="button" className="ghost" data-testid="summaries-run" disabled={!data?.llm || !data.left || busy} onClick={() => void run(() => api.runEntrySummaries()).then(load)}>지금 모두 정리</button>}
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {data && !data.llm && <p className="summaries-off" data-testid="summaries-off">사내 LLM 연동이 꺼져 있어 새로 정리하지 않습니다. 서버 PC 의 설정 › 연동에서 켜 주세요.</p>}
      {data && (
        <div className="summaries-status">
          <label className="summaries-check"><input type="checkbox" data-testid="summaries-auto" checked={data.auto}
            onChange={(event) => void run(() => api.setEntrySummariesAuto(event.target.checked)).then(load)} /> 자동으로 정리</label>
          <span className="muted">근무 시간에는 30분마다 한 건, 평일 19시 ~ 8시와 주말에는 이어서</span>
          <span className="grow" />
          <span className="muted" data-testid="summaries-progress" role="status">
            {running ? `정리하는 중 ${Math.min((job?.done ?? 0) + 1, job?.total ?? 1)}/${job?.total ?? 1}${job?.current ? ` · ${job.current}` : ""}` : `확인할 것 ${ready.length}건 · 정리 전 ${data.left}건`}
          </span>
        </div>
      )}
      {!running && job?.error && <p className="error">마지막 정리에서 실패한 것이 있습니다 — {job.error}</p>}
      {data === null && !error && <p className="muted loading-line" role="status">불러오는 중…</p>}
      {data && items.length === 0 && (
        <EmptyState icon={FileText} testId="summaries-empty">{data.left ? `아직 확인할 정리본이 없습니다. ${data.left}건이 차례를 기다립니다.` : "확인할 정리본이 없습니다."}</EmptyState>
      )}
      {items.length > 0 && (
        <div className="summaries-layout">
          <div className="card summaries-list">
            <div className="summaries-bulk">
              <label className="summaries-check"><input type="checkbox" aria-label="모두 고르기" checked={ready.length > 0 && chosen.length === ready.length} disabled={!ready.length}
                onChange={(event) => setPicked(new Set(event.target.checked ? ready.map((item) => item.key) : []))} /> {chosen.length ? `${chosen.length}건 고름` : "모두"}</label>
              <span className="grow" />
              <button type="button" className="ghost small" title={SKIP_HINT} disabled={!chosen.length || busy} onClick={() => void skip(chosen.map((item) => item.key))}>원문 그대로 쓰기</button>
              <button type="button" className="small" data-testid="summaries-insert-picked" disabled={!chosen.length || busy} onClick={() => void insertPicked()}>고른 것 일지에 넣기</button>
            </div>
            <ul>
              {items.map((item) => (
                <li key={item.key} className={item.key === open ? "on" : ""} data-testid="summary-item">
                  <input type="checkbox" aria-label={`${item.title} 고르기`} disabled={item.state !== "ready"} checked={picked.has(item.key)}
                    onChange={(event) => { const next = new Set(picked); if (event.target.checked) next.add(item.key); else next.delete(item.key); setPicked(next); }} />
                  <button type="button" className="mail-item-open" onClick={() => void keep().then(() => show(item.key))}>
                    <span className="muted summaries-meta">{item.date}{item.state === "failed" ? " · 실패" : ""}</span>
                    <b>{item.title}</b>
                    <span className="muted summaries-meta">{item.project_title}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div className="card summaries-detail" data-testid="summary-detail">
            {!current ? <p className="muted">왼쪽에서 확인할 일지를 고르세요.</p> : (
              <>
                <div className="summaries-title">
                  <h2>{current.title}</h2>
                  <a href={projectLink(current.project_id, { entry: current.entry_id })} target="_blank" rel="noreferrer">일지 열기</a>
                </div>
                {current.state === "failed" && <p className="error">정리하지 못했습니다 — {current.error}</p>}
                <div className="summaries-pair">
                  <label className="summaries-side">정리본 — 고칠 수 있습니다
                    <textarea data-testid="summary-text" value={text} onChange={(event) => setText(event.target.value)} onBlur={() => void keep()} spellCheck={false} />
                  </label>
                  <div className="summaries-side">원문
                    {original === null ? <p className="muted loading-line" role="status">불러오는 중…</p>
                      : <div className="markdown summaries-original" data-testid="summary-original" tabIndex={0} dangerouslySetInnerHTML={{ __html: renderMarkdown(original) }} />}
                  </div>
                </div>
                <div className="form-actions">
                  <button type="button" className="ghost" title={SKIP_HINT} disabled={busy} onClick={() => void skip([current.key])}>원문 그대로 쓰기</button>
                  <button type="button" className="ghost" data-testid="summary-redo" disabled={busy || running || !data?.llm} onClick={() => void run(() => api.redoEntrySummary(current.key)).then((ok) => (ok ? moveOn([current.key]) : undefined))}>다시 정리</button>
                  <button type="button" className="primary" data-testid="summary-insert" disabled={busy || !text.trim()} onClick={() => void insertOne()}>일지에 넣기</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
