import { useEffect, useState } from "react";
import { CalendarDays, Megaphone } from "lucide-react";
import { api } from "../api";
import { isManager } from "../me";
import { attempt } from "../notify";
import type { TeamNotice } from "../types";
import Modal from "./Modal";

/**
 * 432 — 홈 맨 위(탭 바로 위) 공지 띠. [할 일] · [나의 성장] · [팀 현황] 어느 탭에서도 같은 자리에 보인다.
 * 색은 경고(노랑) · 위험(빨강)과 겹치지 않는 "특별" 계열(--ai) — 눈에 띄되 오류로 읽히지 않게.
 * 공지가 없으면 팀원에게는 아무것도 서지 않는다. 팀장 쪽에는 [공지 · 일정 적기] 한 줄만.
 */
export default function TeamNoticeBand({ notices, onChanged }: { notices: TeamNotice[]; onChanged: () => void }) {
  const manager = isManager();
  const [editing, setEditing] = useState<Partial<TeamNotice> | null>(null);
  const [showAll, setShowAll] = useState(false);
  if (!notices.length && !manager) return null;
  return (
    <>
      {notices.length > 0 ? (
        <section className="notice-band" data-testid="notice-band" aria-label="팀 공지">
          {notices.map((item) => (
            <div key={item.id} className="notice-line" data-testid="notice-line">
              <span className="notice-icon" aria-hidden="true"><Megaphone size={18} strokeWidth={2} /></span>
              <b className="notice-title">{item.title}</b>
              {item.memo && <span className="notice-memo">{item.memo}</span>}
              <span className="grow" />
              <span className="notice-until">~{shortDay(item.until ?? item.date)}까지{item.author ? ` · ${item.author}` : ""}</span>
              {manager && (
                <>
                  <button type="button" className="ghost small" onClick={() => setEditing(item)}>고치기</button>
                  <button type="button" className="ghost small" onClick={async () => {
                    if (!window.confirm(`공지 "${item.title}" 를 내릴까요? 삭제 보관함으로 옮깁니다.`)) return;
                    if (await attempt(() => api.deleteNotice(item.id))) onChanged();
                  }}>내리기</button>
                </>
              )}
            </div>
          ))}
          {manager && (
            <span className="notice-tools">
              <button type="button" className="link-button notice-add" onClick={() => setEditing({ kind: "공지" })}>+ 공지 · 일정 적기</button>
              <button type="button" className="link-button notice-add" onClick={() => setShowAll(true)} data-testid="notice-all">모든 공지 · 일정</button>
            </span>
          )}
        </section>
      ) : (
        <p className="notice-empty">
          <span className="muted">띄운 공지가 없습니다 — 팀원 홈 맨 위에 보입니다.</span>
          <button type="button" className="link-button" onClick={() => setEditing({ kind: "공지" })} data-testid="notice-add">+ 공지 · 일정 적기</button>
          <button type="button" className="link-button" onClick={() => setShowAll(true)} data-testid="notice-all">모든 공지 · 일정</button>
        </p>
      )}
      {showAll && <NoticeListDialog onClose={() => setShowAll(false)} onChanged={onChanged} onEdit={(item) => { setShowAll(false); setEditing(item); }} />}
      {editing && <NoticeDialog initial={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); onChanged(); }} />}
    </>
  );
}

export function NoticeDialog({ initial, onClose, onDone }: { initial: Partial<TeamNotice>; onClose: () => void; onDone: () => void }) {
  const today = new Date();
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const [kind, setKind] = useState<"공지" | "일정">(initial.kind ?? "공지");
  const [title, setTitle] = useState(initial.title ?? "");
  const [date, setDate] = useState(initial.date ?? iso(today));
  const [end, setEnd] = useState(initial.end_date ?? "");
  const [memo, setMemo] = useState(initial.memo ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true);
    setError(null);
    try {
      const body = { kind, title, date, end_date: end || null, memo };
      if (initial.id) await api.updateNotice(initial.id, body);
      else await api.createNotice(body);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal label="팀 일정 · 공지" onClose={onClose} busy={busy} className="name-dialog notice-dialog" testId="notice-dialog">
      <h2>{initial.id ? "팀 일정 · 공지 고치기" : "팀 일정 · 공지 적기"}</h2>
      <div className="followup-plan-target" role="radiogroup" aria-label="종류">
        <label><input type="radio" checked={kind === "공지"} onChange={() => setKind("공지")} /> <Megaphone size={14} /> 공지 — 홈 맨 위 띠에 게시 기간 동안</label>
        <label><input type="radio" checked={kind === "일정"} onChange={() => setKind("일정")} /> <CalendarDays size={14} /> 일정 — 다가오는 팀 일정에(30일 안)</label>
      </div>
      <label>제목<input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder={kind === "공지" ? "예: 연말 성과 공유회 발표 자료 제출" : "예: 팀 워크숍"} data-testid="notice-title" /></label>
      <label>{kind === "공지" ? "게시 시작" : "날짜"}<input type="date" value={date} onChange={(e) => setDate(e.target.value)} data-testid="notice-date" /></label>
      <label>{kind === "공지" ? "게시 끝" : "끝 날"} <span className="muted">{kind === "공지" ? "(비우면 2주)" : "(여러 날이면)"}</span><input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
      <label>한 줄 메모 <span className="muted">(선택)</span><input value={memo} onChange={(e) => setMemo(e.target.value)} maxLength={200} placeholder="예: 자료는 12/15까지 공유 폴더에" /></label>
      <p className="hint">사람 없이 팀 전체에 적습니다 — 역량 이력 · 팀역량 숫자에는 들지 않습니다. 팀원은 보기만 합니다.</p>
      {error && <p className="error">{error}</p>}
      <div className="form-actions">
        <span className="grow" />
        <button type="button" className="ghost" onClick={onClose} disabled={busy}>취소</button>
        <button type="button" onClick={() => void save()} disabled={busy || !title.trim() || !date} data-testid="notice-save">{busy ? "저장 중…" : "저장"}</button>
      </div>
    </Modal>
  );
}

function shortDay(iso: string): string {
  const [, m, d] = iso.split("-").map(Number);
  return `${m}/${d}`;
}


/**
 * 434 — 모든 공지 · 일정(팀장 쪽). 띠에는 게시 기간 안의 공지만 서서, 시작일을 앞날로 적은 예약 공지 · 30일 넘게 남은 일정 ·
 * 지난 것은 볼 곳도 고칠 곳도 없었다. 예정 · 게시 중(진행 중) · 지난 것으로 나눠 줄마다 [고치기] · [내리기].
 */
function NoticeListDialog({ onClose, onChanged, onEdit }: { onClose: () => void; onChanged: () => void; onEdit: (item: TeamNotice) => void }) {
  const [items, setItems] = useState<TeamNotice[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.notices().then((data) => setItems(data.items)).catch((err: Error) => setError(err.message));
  useEffect(() => { void load(); }, []);
  const today = todayIso();
  const groups: [string, TeamNotice[]][] = [["게시 중 · 진행 중", []], ["예정", []], ["지난 것", []]];
  for (const item of items ?? []) {
    const end = windowEnd(item);
    if (item.date > today) groups[1][1].push(item);
    else if (end < today) groups[2][1].push(item);
    else groups[0][1].push(item);
  }
  groups[2][1].reverse();
  return (
    <Modal label="모든 공지 · 일정" onClose={onClose} className="name-dialog notice-list-dialog" testId="notice-list-dialog">
      <h2>모든 공지 · 일정</h2>
      <p className="hint">띠에는 게시 기간 안의 공지만 섭니다. 예약해 둔 공지 · 먼 일정 · 지난 것은 여기서 고치거나 내립니다.</p>
      {error && <p className="error">{error}</p>}
      {items === null ? <p className="muted">불러오는 중…</p> : items.length === 0 ? <p className="muted">적은 공지 · 일정이 없습니다.</p> : groups.map(([label, list]) => list.length > 0 && (
        <section key={label} className="notice-group">
          <h3>{label} {list.length}</h3>
          <ul className="home-stale">
            {list.map((item) => (
              <li key={item.id} data-testid="notice-row">
                <span className={item.kind === "공지" ? "tag notice-kind" : "tag"}>{item.kind}</span>
                <span className="due">{item.date}{item.kind === "공지" || (item.end_date && item.end_date !== item.date) ? ` ~ ${windowEnd(item).slice(5)}` : ""}</span>
                <b>{item.title}</b>
                {item.memo && <span className="muted">{item.memo}</span>}
                <span className="grow" />
                <button type="button" className="ghost small" onClick={() => onEdit(item)}>고치기</button>
                <button type="button" className="ghost small" onClick={async () => {
                  if (!window.confirm(`${item.kind} "${item.title}" 를 내릴까요? 삭제 보관함으로 옮깁니다.`)) return;
                  if (await attempt(() => api.deleteNotice(item.id))) { void load(); onChanged(); }
                }}>내리기</button>
              </li>
            ))}
          </ul>
        </section>
      ))}
      <div className="form-actions"><span className="grow" /><button type="button" className="ghost" onClick={onClose}>닫기</button></div>
    </Modal>
  );
}

/** 공지는 끝 날(비우면 시작 + 14일), 일정은 끝 날(비우면 그날) — 서버(`team_notices._with_window`)와 같은 셈 */
function windowEnd(item: TeamNotice): string {
  if (item.end_date) return item.end_date;
  if (item.kind === "일정") return item.date;
  const d = new Date(`${item.date}T00:00:00`);
  d.setDate(d.getDate() + 14);
  return isoOf(d);
}

function isoOf(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function todayIso(): string {
  return isoOf(new Date());
}
