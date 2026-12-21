import { useState } from "react";
import { api } from "../api";
import { notifyError, notifyInfo } from "../notify";
import { projectLink } from "../nav";
import { isManager } from "../me";
import { isReadonly } from "../readonly";

export type StartDue = { total: number; items: { id: string; title: string; start_date: string; days: number; owners: string[] }[] };

/**
 * 513 — 시작일이 지났는데 아직 '예정'인 과제. 상태는 자동으로 바꾸지 않는다(시작일은 계획 날짜 — 실제 착수는 팀장이 확인).
 * 골라서 [진행 중으로](과제마다 진행일지에 상태 줄) · 줄마다 [시작일 미루기].
 */
export default function StartDueBox({ data, onChanged }: { data: StartDue; onChanged: () => void }) {
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [moving, setMoving] = useState<{ id: string; date: string } | null>(null);
  const canAct = isManager() && !isReadonly();
  const all = data.items.length > 0 && data.items.every((item) => checked.has(item.id));
  const toggle = (id: string, on: boolean) => setChecked((now) => {
    const next = new Set(now);
    if (on) next.add(id); else next.delete(id);
    return next;
  });
  const start = async () => {
    const ids = [...checked];
    if (ids.length === 0) return;
    setBusy(true);
    try {
      const res = await api.bulkProjects({ ids, status: "in_progress" });
      notifyInfo(`${res.done.length}건을 진행 중으로 바꿨습니다 — 과제마다 진행일지에 한 줄 남겼습니다.${res.failed.length ? ` (못 바꾼 ${res.failed.length}건: ${res.failed[0].error})` : ""}`);
      setChecked(new Set());
      onChanged();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const postpone = async () => {
    if (!moving || !moving.date) return;
    setBusy(true);
    try {
      await api.updateProject(moving.id, { start_date: moving.date });
      notifyInfo(`${moving.id} 의 시작일을 ${moving.date} 로 미뤘습니다.`);
      setMoving(null);
      onChanged();
    } catch (err) {
      notifyError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);

  return (
    <section className="wk-box wk-check" data-tone={"check"} data-testid="home-start-due">
      <p className="hint">
        <b>시작일이 지난 예정 과제 {data.total}건</b> 상태는 저절로 바뀌지 않습니다 — 시작했으면 골라서 [진행 중으로], 아직이면 [시작일 미루기].
      </p>
      {canAct && (
        <div className="start-due-actions">
          <label className="check-label">
            <input type="checkbox" checked={all} aria-label="모두 선택"
              onChange={(e) => setChecked(e.target.checked ? new Set(data.items.map((item) => item.id)) : new Set())} />
            모두 선택
          </label>
          <button type="button" className="primary small" disabled={busy || checked.size === 0} data-testid="start-due-go" onClick={() => void start()}>
            {checked.size > 0 ? `${checked.size}건 진행 중으로` : "진행 중으로"}
          </button>
        </div>
      )}
      <ul className="home-stale home-start-due">
        {data.items.map((item) => (
          <li key={item.id}>
            {canAct && <input type="checkbox" checked={checked.has(item.id)} aria-label={`${item.title} 고르기`} onChange={(e) => toggle(item.id, e.target.checked)} />}
            <span className="due due-warn" title={`시작일 ${item.start_date}`}>{item.start_date} · {item.days}일 지남</span>
            <a href={projectLink(item.id)}>{item.title}</a>
            {item.owners.length > 0 && <span className="muted">{item.owners.join(", ")}</span>}
            {canAct && (moving?.id === item.id ? (
              <span className="start-due-move">
                <input type="date" value={moving.date} min={tomorrow} aria-label="새 시작일" data-testid="start-due-date"
                  onChange={(e) => setMoving({ id: item.id, date: e.target.value })} />
                <button type="button" className="ghost small" disabled={busy || !moving.date} data-testid="start-due-save" onClick={() => void postpone()}>미루기</button>
                <button type="button" className="link-button" onClick={() => setMoving(null)}>그만두기</button>
              </span>
            ) : (
              <button type="button" className="link-button" data-testid="start-due-move" onClick={() => setMoving({ id: item.id, date: "" })}>시작일 미루기</button>
            ))}
          </li>
        ))}
      </ul>
      {data.total > data.items.length && <p className="hint">앞의 {data.items.length}건만 보입니다 — 바꾸면 나머지가 올라옵니다.</p>}
    </section>
  );
}
